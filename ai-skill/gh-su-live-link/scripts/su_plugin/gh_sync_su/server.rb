require 'sketchup.rb'
require 'json'

module GHSyncSU
  module Server
    extend self

    @timer_running = false
    @last_mtime = nil

    def sync_file_path
      File.join(Dir.home, 'gh_sync_payload.json')
    end

    def show_file_path
      UI.messagebox("GH Sync 文件路径：\n#{sync_file_path}")
    end

    def watching?
      !!@timer_running
    end

    def start_watch
      if @timer_running
        UI.messagebox("GH Sync 文件监听已经在运行。")
        return
      end

      @timer_running = true
      UI.start_timer(1.0, true) do
        begin
          check_file_update if @timer_running
        rescue => e
          puts "GH Sync watch error: #{e.message}"
          puts e.backtrace.join("\n")
        end
      end

      UI.messagebox("GH Sync 文件监听已启动。\n监听文件：\n#{sync_file_path}")
    end

    def stop_watch(quiet = false)
      @timer_running = false
      UI.messagebox("GH Sync 文件监听已停止。") unless quiet
    end

    def import_now
      unless File.exist?(sync_file_path)
        UI.messagebox("同步文件不存在：\n#{sync_file_path}")
        return
      end

      begin
        text = File.read(sync_file_path)
        payload = JSON.parse(text)
        import_payload(payload)
        UI.messagebox("已手动导入同步文件。")
      rescue => e
        UI.messagebox("导入失败：\n#{e.message}")
      end
    end

    def check_file_update
      path = sync_file_path
      return unless File.exist?(path)

      mtime = File.mtime(path)
      return if @last_mtime && mtime <= @last_mtime

      @last_mtime = mtime

      # The Rhino side publishes with a rename that can collide with this read.
      # Treat a failed read or a half-written file as "try again next tick"
      # instead of losing the update.
      begin
        text = File.read(path)
      rescue StandardError
        @last_mtime = nil
        return
      end

      begin
        payload = JSON.parse(text)
      rescue JSON::ParserError
        @last_mtime = nil
        return
      end

      import_payload(payload)

      puts "GH Sync imported: #{path} @ #{mtime}"
    end

    def import_payload(payload)
      model = Sketchup.active_model
      raise 'No active SketchUp model.' unless model

      model.start_operation('GH Sync Import', true)

      root_group = find_or_create_root_group(model, root_name_for(payload))
      entities = root_group.entities
      entities.clear!

      units_scale = unit_scale(payload['units'])

      # Materials the user painted by hand inside SketchUp win over anything
      # the GH side sends, so a solve never undoes a material choice.
      map = material_map(root_group)

      objects = payload['objects'] || []
      @used_materials = []
      @split = 0
      @repaired = 0
      # Block definitions + component instances (Rhino blocks -> SketchUp
      # components).  Flat payloads without these keys keep working as before.
      @payload_root = root_name_for(payload)
      @definitions = payload['definitions'] || {}
      @definition_cache = {}
      objects.each do |obj|
        import_object(entities, obj, units_scale, map)
      end
      drop_unused_materials

      if @split > 0 || @repaired > 0
        puts "GH Sync: #{@split} polygon(s) split for planarity, " \
             "#{@repaired} object(s) rebuilt as triangles to recover lost faces"
      end

      model.commit_operation
    rescue => e
      model.abort_operation if model
      raise e
    end

    DEFAULT_ROOT = 'GH_Sync_Root'.freeze

    # Several GH definitions can feed one model. Each one names its own root
    # group in the payload so a solve in one does not wipe another's geometry.
    def root_name_for(payload)
      name = payload['root'].to_s.strip
      name.empty? ? DEFAULT_ROOT : name
    end

    def find_or_create_root_group(model, name = DEFAULT_ROOT)
      model.entities.each do |ent|
        next unless ent.is_a?(Sketchup::Group)
        next unless ent.get_attribute('gh_sync', 'root') == true
        return ent if ent.name == name
      end

      group = model.entities.add_group
      group.name = name
      group.set_attribute('gh_sync', 'root', true)
      group
    end

    # Rhino payload placement (column-major 16 values in payload mm) ->
    # SketchUp transformation (internally inches, so only the origin scales).
    def build_transformation(values, units_scale)
      return Geom::Transformation.new if values.nil? || values.length < 16

      a = values.map { |v| v.to_f }
      s = units_scale.to_f
      a[12] *= s
      a[13] *= s
      a[14] *= s
      Geom::Transformation.new(a)
    rescue StandardError
      Geom::Transformation.new
    end

    # Rhino block definitions become SketchUp component definitions, one per
    # definition, reused by every instance of it in the payload.  Our own
    # definitions are tagged with a gh_sync/rh_def marker so a foreign
    # definition with the same name is never touched.
    def find_or_create_component_definition(key, data, units_scale)
      marker = "#{@payload_root}|#{key}"
      return @definition_cache[marker] if @definition_cache[marker]

      @definition_cache[marker] = nil # guard against cyclic references
      model = Sketchup.active_model
      defn = nil
      model.definitions.each do |d|
        next unless d.respond_to?(:get_attribute)
        if d.get_attribute('gh_sync', 'rh_def') == marker
          defn = d
          break
        end
      end

      if defn
        defn.entities.clear!
      else
        wanted = data['name'].to_s.strip
        wanted = 'Rh_Block' if wanted.empty?
        defn = model.definitions.add(unique_definition_name(model, wanted))
      end

      (data['objects'] || []).each do |sub|
        import_definition_object(defn, sub, units_scale)
      end

      begin
        defn.set_attribute('gh_sync', 'rh_def', marker)
      rescue StandardError
        nil
      end
      @definition_cache[marker] = defn
      defn
    end

    def unique_definition_name(model, base)
      return base if model.definitions[base].nil?

      i = 2
      loop do
        candidate = "#{base}_#{i}"
        return candidate if model.definitions[candidate].nil?
        i += 1
      end
    end

    # One geometry object inside a component definition: mesh / polyline /
    # point, or a nested block (nested component instance).
    def import_definition_object(defn, obj, units_scale)
      entities = defn.entities
      case obj['type']
      when 'mesh'
        before = {}
        entities.grep(Sketchup::Face).each { |f| before[f] = true }
        import_mesh(entities, obj, units_scale)
        mat = resolve_material(obj['material'], obj['name'].to_s, {})
        if mat
          entities.grep(Sketchup::Face).each do |f|
            next if before[f]
            begin
              f.material = mat
              f.back_material = mat
            rescue StandardError
              nil
            end
          end
          @used_materials << mat.name
        end
      when 'polyline'
        import_polyline(entities, obj, units_scale)
      when 'point'
        import_point(entities, obj, units_scale)
      when 'block'
        child_key = obj['definition']
        child_data = @definitions[child_key]
        return unless child_data
        child = find_or_create_component_definition(child_key, child_data, units_scale)
        return unless child
        begin
          inst = entities.add_instance(child, build_transformation(obj['transform'], units_scale))
          nm = obj['name'].to_s
          inst.name = nm unless nm.empty?
          mat = resolve_material(obj['material'], nm, {})
          if mat
            inst.material = mat
            @used_materials << mat.name
          end
        rescue StandardError => e
          puts "GH Sync: nested block import failed: #{e.message}"
        end
      end
    rescue StandardError => e
      puts "GH Sync: definition part failed: #{e.message}"
    end

    def import_object(parent_entities, obj, units_scale, map = {})
      type = obj['type']
      name = obj['name'] || 'GH_Object'

      case type
      when 'group'
        # Rhino group -> SketchUp group with its children inside.
        group = parent_entities.add_group
        group.name = name
        group.set_attribute('gh_sync', 'source_id', obj['id']) if obj['id']
        apply_material(group, obj['material'], name, map)
        (obj['objects'] || obj['children'] || []).each do |sub|
          import_object(group.entities, sub, units_scale, map)
        end
        return group
      when 'block'
        # Rhino block instance -> SketchUp component instance of the shared
        # component definition.
        key = obj['definition']
        data = @definitions[key]
        unless data
          puts "GH Sync: block '#{name}' references unknown definition #{key}"
          return nil
        end
        defn = find_or_create_component_definition(key, data, units_scale)
        return nil unless defn
        begin
          inst = parent_entities.add_instance(defn, build_transformation(obj['transform'], units_scale))
          inst.name = name unless name.to_s.empty?
          inst.set_attribute('gh_sync', 'source_id', obj['id']) if obj['id']
          apply_material(inst, obj['material'], name, map)
          return inst
        rescue StandardError => e
          puts "GH Sync: block import failed (#{name}): #{e.message}"
          return nil
        end
      end

      group = parent_entities.add_group
      group.name = name
      group.set_attribute('gh_sync', 'source_id', obj['id']) if obj['id']

      apply_material(group, obj['material'], name, map)

      case type
      when 'mesh'
        import_mesh(group.entities, obj, units_scale)
      when 'polyline'
        import_polyline(group.entities, obj, units_scale)
      when 'point'
        import_point(group.entities, obj, units_scale)
      else
        puts "Unsupported object type: #{type}"
      end
      group
    end

    # ------------------------------------------------------------------ #
    # materials
    #
    # Resolution order, highest priority first:
    #   1. the map the user built inside SketchUp (survives every solve)
    #   2. a SketchUp material named in the payload
    #   3. an image texture path in the payload
    #   4. a plain RGBA colour (GHSyncMat_*)
    # ------------------------------------------------------------------ #

    MATERIAL_MAP_KEY = 'material_map'.freeze

    def material_map(root)
      return {} unless root
      raw = root.get_attribute('gh_sync', MATERIAL_MAP_KEY)
      return {} if raw.nil? || raw.to_s.strip.empty?
      data = JSON.parse(raw.to_s)
      data.is_a?(Hash) ? data : {}
    rescue StandardError
      {}
    end

    def save_material_map(root, map)
      root.set_attribute('gh_sync', MATERIAL_MAP_KEY, JSON.generate(map))
    end

    def su_material(name)
      key = name.to_s.strip
      return nil if key.empty?
      Sketchup.active_model.materials[key]
    end

    # Resolve the SketchUp material a payload material block asks for, without
    # assigning it anywhere (component definition faces are painted directly).
    def resolve_material(material_data, obj_name = nil, map = {})
      mat = nil

      if obj_name && map[obj_name]
        mat = resolve_spec(map[obj_name])
        puts "GH Sync: #{obj_name} -> '#{map[obj_name]}' (not found)" if mat.nil?
      end

      if mat.nil? && material_data
        name = material_data['name'].to_s.strip
        if !name.empty?
          src = su_material(name)
          if src
            scale = material_data['scale']
            mat = scale && scale.to_f > 0 ? derived_material(src, scale.to_f) : src
          else
            puts "GH Sync: SU material '#{name}' not found in this model"
          end
        end

        mat ||= texture_material(material_data['texture'], material_data['scale']) if material_data['texture']

        if mat.nil? && material_data['color'] && material_data['color'].length >= 3
          mat = sync_material(material_data['color'])
        end
      end

      mat
    end

    def apply_material(group, material_data, obj_name = nil, map = {})
      mat = resolve_material(material_data, obj_name, map)
      return unless mat

      begin
        group.material = mat
      rescue StandardError
        return
      end
      @used_materials << mat.name
    end

    # A map entry is "material name" or "material name|<scale mm>".
    def resolve_spec(spec)
      name, scale = spec.to_s.split('|', 2)
      src = su_material(name)
      return nil unless src
      return src unless scale && scale.to_f > 0
      derived_material(src, scale.to_f)
    end

    COPY_PREFIX = 'GHSyncCopy2_'.freeze

    def parse_copy_name(name)
      m = /\A#{Regexp.escape(COPY_PREFIX)}(.+)_(\d+)\z/.match(name.to_s)
      m ? [m[1], m[2].to_i] : nil
    end

    # What to store for a group's current material: copies collapse back to
    # "<original>|<scale>" so the scale survives a solve too.
    def material_spec(mat)
      return nil unless mat
      parsed = parse_copy_name(mat.name)
      parsed ? "#{parsed[0]}|#{parsed[1]}" : mat.name
    end

    # A copy of a SketchUp material whose texture scale can be set without
    # touching the original, which other parts of the model may rely on.
    #
    # Material#texture= only accepts a path, and library materials keep their
    # image inside the .skm, so the texture is written to a temp file first.
    def derived_material(src, scale_mm)
      model = Sketchup.active_model
      key = "GHSyncCopy2_#{src.name}_#{scale_mm.to_i}"
      key = key[0, 180]
      cached = model.materials[key]
      return cached if cached

      mat = model.materials.add(key)
      mat.alpha = src.alpha
      if src.texture
        begin
          tmp = File.join(ENV['TEMP'] || Dir.tmpdir,
                          "gh_sync_tex_#{src.name.hash.abs}.jpg")
          src.texture.write(tmp, true) unless File.exist?(tmp)
          mat.texture = tmp
          mat.texture.size = scale_mm.to_mm
        rescue StandardError => e
          puts "GH Sync: texture copy failed for #{src.name}: #{e.message}"
        end
      else
        mat.color = src.color
      end
      mat
    rescue StandardError
      src
    end

    # One material per colour, reused across the whole import. Updating the
    # colour in place means dragging a colour slider in GH does not leave a
    # trail of GHSyncMat_* materials behind.
    def sync_material(color)
      model = Sketchup.active_model
      mat_name = "GHSyncMat_#{color.join('_')}"
      mat = model.materials[mat_name]
      mat ||= model.materials.add(mat_name)

      alpha = color.length >= 4 ? color[3].to_i : 255
      mat.color = Sketchup::Color.new(
        color[0].to_i,
        color[1].to_i,
        color[2].to_i,
        alpha
      )
      mat
    end

    def texture_material(path, scale_mm = nil)
      p = path.to_s.strip
      return nil if p.empty? || !File.exist?(p)
      model = Sketchup.active_model
      mat_name = "GHSyncTex_#{File.basename(p, File.extname(p))}"
      mat = model.materials[mat_name] || model.materials.add(mat_name)
      mat.texture = p
      begin
        mat.texture.size = scale_mm.to_f.to_mm if scale_mm && scale_mm.to_f > 0
      rescue StandardError
        nil
      end
      mat
    rescue StandardError
      nil
    end

    def drop_unused_materials
      model = Sketchup.active_model
      used = @used_materials || []
      stale = []
      model.materials.each do |m|
        next unless m.name.start_with?('GHSyncMat_', 'GHSyncTex_', 'GHSyncCopy')
        stale << m unless used.include?(m.name)
      end
      stale.each { |m| model.materials.remove(m) rescue nil }
    end

    # ------------------------------------------------------------------ #
    # material commands (SketchUp side)
    # ------------------------------------------------------------------ #

    def gh_roots(model = Sketchup.active_model)
      roots = []
      model.entities.each do |ent|
        next unless ent.is_a?(Sketchup::Group)
        next unless ent.get_attribute('gh_sync', 'root') == true
        roots << ent
      end
      roots
    end

    # The root a command should act on: the one containing the selection,
    # else the only one in the model.
    def target_root(model = Sketchup.active_model)
      roots = gh_roots(model)
      return nil if roots.empty?
      return roots.first if roots.size == 1

      sel = model.selection
      hit = roots.find do |r|
        sel.any? { |e| e == r || (e.respond_to?(:parent) && ancestor_of?(r, e)) }
      end
      hit || roots.first
    end

    def ancestor_of?(group, ent)
      node = ent
      while node.respond_to?(:parent)
        node = node.parent
        return true if node == group
        break unless node.respond_to?(:parent)
      end
      false
    rescue StandardError
      false
    end

    # Rename GHSyncMat_<rgb> to the material currently on the group, so a
    # re-solve keeps it. Run after painting materials by hand with the
    # paint bucket.
    # Things a material can be assigned to / remembered from: the per-object
    # groups of flat payloads, Rhino-group groups and block instances
    # (component instances) after the group/block update.
    def material_holder?(entity)
      entity.is_a?(Sketchup::Group) || entity.is_a?(Sketchup::ComponentInstance)
    end

    def holder_name(entity)
      name = entity.respond_to?(:name) ? entity.name.to_s : ''
      if name.empty? && entity.is_a?(Sketchup::ComponentInstance)
        name = entity.definition.name.to_s
      end
      name
    end

    def remember_materials
      model = Sketchup.active_model
      root = target_root(model)
      unless root
        UI.messagebox('没有找到 GH 同步组。先用 GH 推一次模型。')
        return
      end

      map = material_map(root)
      added = []
      root.entities.each do |g|
        next unless material_holder?(g)
        nm = holder_name(g)
        next if nm.empty?
        spec = material_spec(g.material)
        next unless spec
        next if spec.start_with?('GHSyncMat_', 'GHSyncTex_')
        next if map[nm] == spec
        map[nm] = spec
        added << "#{nm} -> #{spec}"
      end

      save_material_map(root, map)

      if added.empty?
        UI.messagebox("没有新的 SU 材质需要记住。\n当前映射：\n#{format_map(map)}")
      else
        UI.messagebox("已记住 #{added.size} 个 SU 材质，GH 刷新后会保留：\n#{added.join("\n")}")
      end
      added
    end

    def format_map(map)
      map.empty? ? '（空）' : map.map { |k, v| "#{k} -> #{v}" }.join("\n")
    end

    # Assign one SketchUp material to every child group of a GH root and
    # remember it, so solves keep it.
    def assign_material(name, only = nil, quiet = false, scale = nil)
      model = Sketchup.active_model
      root = target_root(model)
      unless root
        UI.messagebox('没有找到 GH 同步组。') unless quiet
        return
      end

      mat = su_material(name)
      unless mat
        unless quiet
          UI.messagebox("当前模型里没有名为「#{name}」的材质。\n可以先从材质面板选一个，再点 Remember。")
        end
        return
      end

      spec = scale && scale.to_f > 0 ? "#{mat.name}|#{scale.to_f.round}" : mat.name
      target = scale && scale.to_f > 0 ? derived_material(mat, scale.to_f) : mat

      model.start_operation('GH Sync Material', true)
      map = material_map(root)
      n = 0
      root.entities.each do |g|
        next unless material_holder?(g)
        nm = holder_name(g)
        next if nm.empty?
        next if only && nm != only
        begin
          g.material = target
        rescue StandardError
          next
        end
        map[nm] = spec
        n += 1
      end
      save_material_map(root, map)
      model.commit_operation

      UI.messagebox("已把材质「#{spec}」赋给 #{n} 个组，并记住映射。") unless quiet
      n
    end

    def list_materials
      model = Sketchup.active_model
      textured = []
      plain = []
      model.materials.each do |m|
        (m.texture ? textured : plain) << m.name
      end
      puts "GH Sync: #{textured.size} textured / #{plain.size} plain materials"
      textured.sort.each { |n| puts "  [tex] #{n}" }
      UI.messagebox("当前模型：#{model.materials.size} 个材质，其中 #{textured.size} 个带贴图。\n带贴图的材质名已打印到 Ruby Console。")
      { textured: textured.sort, plain: plain.sort }
    end

    # ------------------------------------------------------------------ #
    # menu
    # ------------------------------------------------------------------ #

    def ensure_menu
      # add_submenu reuses an existing submenu of the same name, and this
      # guard keeps a reload from adding the items a second time.
      return @submenu if @submenu

      sub = UI.menu('Extensions').add_submenu('GH Sync')
      @submenu = sub

      sub.add_item('Start File Watch') { start_watch }
      sub.add_item('Stop File Watch') { stop_watch }
      sub.add_item('Import Now') { import_now }
      sub.add_separator
      sub.add_item('Remember SU Materials') { remember_materials }
      sub.add_item('Apply SU Material to GH Groups...') { prompt_assign_material }
      sub.add_item('List SU Materials') { list_materials }
      sub.add_separator
      sub.add_item('Push Selection to GH') { GHSyncSU::SelectionPush.push(false) }
      sub.add_item('Watch Selection -> GH') { GHSyncSU::SelectionPush.toggle_watch }
      sub.add_separator
      sub.add_item('Export Grid for Alignment') { GHSyncSU::GridPush.push(false) }
      sub.add_item('Show Grid Alignment Result') { UI.messagebox(GHSyncSU::GridPush.result_report) }
      sub.add_separator
      sub.add_item('Show Sync File Path') { show_file_path }
      sub
    end

    def prompt_assign_material
      root = target_root(Sketchup.active_model)
      unless root
        UI.messagebox('没有找到 GH 同步组。')
        return
      end
      puts "GH Sync: materials in this model"
      Sketchup.active_model.materials.map(&:name).sort.each { |n| puts "  #{n}" }

      input = UI.inputbox(
        ['SU 材质名', '贴图尺寸 mm（0 = 用材质原尺寸）'],
        ['', '0'],
        '把 SU 材质应用到 ' + root.name
      )
      return unless input

      name = input[0].to_s.strip
      scale = input[1].to_f
      assign_material(name, nil, false, scale > 0 ? scale : nil)
    end

    # SketchUp's own planarity tolerance measures ~0.05 mm (0.002"), and a
    # polygon further off its best-fit plane than that is dropped without a
    # word. Measured on a real Rhino brep export: every quad within 0.048 mm
    # survived, every one past 0.051 mm vanished. Split only those, so plain
    # quads stay whole instead of turning into triangle pairs.
    def planar_tol
      0.05.mm.to_f
    end

    def import_mesh(entities, obj, units_scale)
      vertices = obj['vertices'] || []
      faces = obj['faces'] || []
      return if vertices.empty? || faces.empty?

      points = vertices.map { |v| scale_point(v, units_scale) }
      polys = split_polygons(faces, points, planar_tol)
      return if polys.empty?

      # Several parts can share one Entities collection (a component
      # definition holds one geometry object per material), so the area check
      # may only look at the faces this call added.
      before = {}
      entities.grep(Sketchup::Face).each { |f| before[f] = true }

      add_polygons(entities, polys, points)

      # add_faces_from_mesh drops a polygon it cannot build and says nothing,
      # which is how a group could end up with 2 faces where 3 were sent: the
      # non-planar quad vanished and the triangles around it survived. Compare
      # area instead of face count - SketchUp merges coplanar faces, so the
      # count is legitimately lower even when nothing is missing.
      expected = polys.inject(0.0) { |sum, p| sum + polygon_area(p, points) }
      actual = entities.grep(Sketchup::Face).inject(0.0) { |sum, f| before[f] ? sum : sum + f.area }
      return if expected <= 0.0 || actual >= expected - (expected * 1e-4)

      rebuild_as_triangles(entities, polys, points, before)
      @repaired = (@repaired || 0) + 1
    end

    def add_polygons(entities, polys, points)
      mesh = Geom::PolygonMesh.new

      # PolygonMesh welds coincident points, so payload indices can drift.
      # Map each payload vertex index to the index add_point actually returned.
      remap = Array.new(points.size)
      points.each_with_index { |p, i| remap[i] = mesh.add_point(p) }

      polys.each do |poly|
        idx = poly.map { |i| remap[i] }.compact
        next if idx.uniq.size < 3

        mesh.add_polygon(idx)
      end

      entities.add_faces_from_mesh(mesh)
    end

    # Triangles are planar by definition, so they always survive. Used only
    # when the area check proves something still went missing.  With a
    # `before` set only the faces added by this import are replaced; nil keeps
    # the old "this Entities belongs to one object" behaviour.
    def rebuild_as_triangles(entities, polys, points, before = nil)
      if before
        entities.grep(Sketchup::Face).each { |f| entities.erase_entities(f) unless before[f] }
      else
        entities.clear!
      end
      polys.each do |poly|
        triangulate(poly, points).each do |tri|
          a, b, c = tri.map { |i| points[i] }
          next if a == b || b == c || c == a

          begin
            entities.add_face(a, b, c)
          rescue StandardError
            nil
          end
        end
      end
    end

    def split_polygons(faces, points, tol)
      out = []
      faces.each do |f|
        poly = f.map { |i| i.to_i }
        poly = poly[0...-1] if poly.size > 3 && poly.first == poly.last
        poly = poly.uniq
        next if poly.size < 3

        if poly.size == 3 || planar?(poly, points, tol)
          out << poly
        else
          out.concat(triangulate(poly, points))
          @split = (@split || 0) + 1
        end
      end
      out
    end

    def planar?(poly, points, tol)
      pts = poly.map { |i| points[i] }
      normal = newell_normal(pts)
      return true if normal.nil?

      origin = pts[0]
      pts.all? { |p| (p - origin).dot(normal).abs <= tol }
    end

    def newell_normal(pts)
      nx = ny = nz = 0.0
      pts.each_with_index do |a, i|
        b = pts[(i + 1) % pts.size]
        nx += (a.y - b.y) * (a.z + b.z)
        ny += (a.z - b.z) * (a.x + b.x)
        nz += (a.x - b.x) * (a.y + b.y)
      end
      vec = Geom::Vector3d.new(nx, ny, nz)
      return nil if vec.length < 1e-12

      vec.normalize
    end

    def polygon_area(poly, points)
      pts = poly.map { |i| points[i] }
      nx = ny = nz = 0.0
      pts.each_with_index do |a, i|
        b = pts[(i + 1) % pts.size]
        nx += (a.y - b.y) * (a.z + b.z)
        ny += (a.z - b.z) * (a.x + b.x)
        nz += (a.x - b.x) * (a.y + b.y)
      end
      0.5 * Math.sqrt(nx * nx + ny * ny + nz * nz)
    end

    # Ear clipping on a projection of the polygon onto its own best-fit plane.
    # A fan would be wrong for the concave outlines Rhino breps sometimes hand
    # over, so this walks ears and skips the ones that swallow another vertex.
    def triangulate(poly, points)
      return [poly] if poly.size == 3

      flat = project_flat(poly, points)
      return [poly] if flat.nil?

      ear_clip(poly, flat)
    end

    def project_flat(poly, points)
      pts = poly.map { |i| points[i] }
      normal = newell_normal(pts)
      return nil if normal.nil?

      ref = normal.x.abs > 0.9 ? Geom::Vector3d.new(0.0, 1.0, 0.0) : Geom::Vector3d.new(1.0, 0.0, 0.0)
      axis_u = ref.cross(normal)
      return nil if axis_u.length < 1e-12

      axis_u.normalize
      axis_v = normal.cross(axis_u)
      origin = pts[0]
      pts.map do |p|
        d = p - origin
        [d.dot(axis_u), d.dot(axis_v)]
      end
    end

    def ear_clip(poly, flat)
      n = flat.size
      signed = 0.0
      n.times do |i|
        j = (i + 1) % n
        signed += (flat[i][0] * flat[j][1]) - (flat[j][0] * flat[i][1])
      end

      order = (0...n).to_a
      order.reverse! if signed < 0

      tris = []
      guard = 0
      limit = 4 * n * n
      while order.size > 3 && guard < limit
        guard += 1
        cut = false
        order.size.times do |k|
          a = order[(k - 1) % order.size]
          b = order[k]
          c = order[(k + 1) % order.size]
          next unless convex_2d?(flat[a], flat[b], flat[c])
          next if order.any? { |m| m != a && m != b && m != c && inside_2d?(flat[m], flat[a], flat[b], flat[c]) }

          tris << [poly[a], poly[b], poly[c]]
          order.delete_at(k)
          cut = true
          break
        end
        break unless cut
      end

      if order.size == 3
        tris << [poly[order[0]], poly[order[1]], poly[order[2]]]
      elsif order.size > 3
        (1...(order.size - 1)).each do |k|
          tris << [poly[order[0]], poly[order[k]], poly[order[k + 1]]]
        end
      end
      tris
    end

    def convex_2d?(a, b, c)
      ((b[0] - a[0]) * (c[1] - a[1])) - ((b[1] - a[1]) * (c[0] - a[0])) > 0.0
    end

    def inside_2d?(p, a, b, c)
      d1 = ((b[0] - a[0]) * (p[1] - a[1])) - ((b[1] - a[1]) * (p[0] - a[0]))
      d2 = ((c[0] - b[0]) * (p[1] - b[1])) - ((c[1] - b[1]) * (p[0] - b[0]))
      d3 = ((a[0] - c[0]) * (p[1] - c[1])) - ((a[1] - c[1]) * (p[0] - c[0]))
      d1 >= 0.0 && d2 >= 0.0 && d3 >= 0.0
    end

    def import_polyline(entities, obj, units_scale)
      points = obj['points'] || []
      return if points.length < 2

      pts = points.map { |p| scale_point(p, units_scale) }
      entities.add_edges(pts)
    end

    def import_point(entities, obj, units_scale)
      pt = obj['point']
      return unless pt

      p = scale_point(pt, units_scale)
      size = 10.mm

      entities.add_line(
        Geom::Point3d.new(p.x - size, p.y, p.z),
        Geom::Point3d.new(p.x + size, p.y, p.z)
      )
      entities.add_line(
        Geom::Point3d.new(p.x, p.y - size, p.z),
        Geom::Point3d.new(p.x, p.y + size, p.z)
      )
      entities.add_line(
        Geom::Point3d.new(p.x, p.y, p.z - size),
        Geom::Point3d.new(p.x, p.y, p.z + size)
      )
    end

    def scale_point(arr, units_scale)
      x = arr[0].to_f * units_scale
      y = arr[1].to_f * units_scale
      z = arr[2].to_f * units_scale
      Geom::Point3d.new(x, y, z)
    end

    def unit_scale(units)
      case units.to_s.downcase
      when 'mm'
        1.0.mm
      when 'cm'
        1.0.cm
      when 'm'
        1.0.m
      when 'inch', 'in'
        1.0
      when 'ft', 'foot', 'feet'
        12.0
      else
        1.0.mm
      end
    end
  end
end
