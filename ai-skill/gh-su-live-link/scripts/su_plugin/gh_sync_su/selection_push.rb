require 'sketchup.rb'
require 'json'

# SketchUp -> Grasshopper direction.
#
# The forward bridge (gh_su_live.py + Server) pushes GH geometry into SketchUp.
# This module walks the other way: whatever the user has selected in SketchUp
# is exported to ~/gh_sync_selection.json, which a listener inside Rhino
# rebuilds on a dedicated layer. A Geometry Pipeline pointed at that layer
# then sees SketchUp geometry as live Grasshopper input.
#
# SketchUp has no selection-changed event, so the watcher polls a cheap
# signature (entity ids + bounds) and only exports when it actually changes.
module GHSyncSU
  module SelectionPush
    extend self

    PATH_NAME = 'gh_sync_selection.json'
    LAYER_NAME = 'SU_Selection'
    POLL_INTERVAL = 0.35
    MAX_FACES = 1_000_000
    MAX_EDGES = 200_000
    VERT_TOL = 0.1   # mm, vertex welding tolerance inside one material bucket
    ROOT_ATTR = 'gh_sync'.freeze

    @watching = false
    @last_sig = nil
    @pushes = 0
    @last_faces = 0
    @last_curves = 0
    @last_error = nil

    def path
      File.join(Dir.home, PATH_NAME)
    end

    def status
      {
        watching: @watching,
        pushes: @pushes,
        faces: @last_faces,
        curves: @last_curves,
        error: @last_error,
        path: path,
        exists: File.exist?(path)
      }
    end

    # ------------------------------------------------------------------ #
    # export
    # ------------------------------------------------------------------ #

    def signature(selection = Sketchup.active_model.selection)
      parts = []
      selection.each do |e|
        b = e.bounds
        parts << [
          e.entityID,
          b.min.x.round(1), b.min.y.round(1), b.min.z.round(1),
          b.max.x.round(1), b.max.y.round(1), b.max.z.round(1)
        ]
      end
      parts.sort.hash
    rescue StandardError
      nil
    end

    def push(quiet = true)
      model = Sketchup.active_model
      selection = model.selection

      if selection.empty?
        @last_error = 'selection empty'
        UI.messagebox('先在 SketchUp 里选中要送去 GH 的物体。') unless quiet
        return nil
      end

      payload = build_payload(model, selection)
      if payload.nil? || payload[:objects].empty?
        @last_error = 'no geometry in selection'
        UI.messagebox('选中的东西里没有可导出的面或线。') unless quiet
        return nil
      end

      write_payload(payload)
      @pushes += 1
      @last_faces = payload[:stats][:faces]
      @last_curves = payload[:stats][:curves]
      @last_error = nil
      @last_sig = signature(selection)

      unless quiet
        s = payload[:stats]
        note = s[:truncated] ? "\n注意：超过 #{MAX_FACES} 面 / #{MAX_EDGES} 线上限，只推了前面的部分。" : ''
        UI.messagebox("已推送 #{s[:objects]} 个对象（#{s[:nodes]} 个组/组件节点：组 #{s[:groups].to_i}，组件 #{s[:components].to_i} 个实例 / #{s[:definitions].to_i} 个定义 → Rhino 块）\n#{s[:faces]} 面 / #{s[:curves]} 条线 → Rhino 图层 #{LAYER_NAME}。#{note}\n\n在 Grasshopper 里用 Geometry Pipeline 引用这个图层即可；组与组件在 Rhino 中还原为组和块。")
      end
      payload[:stats]
    rescue StandardError => e
      @last_error = "#{e.class}: #{e.message}"
      puts "SU->GH push error: #{e.message}"
      puts e.backtrace.join("\n")
      nil
    end

    def build_payload(model, selection)
      objects = []
      budget = [0]
      edge_budget = [0]
      skipped_sync = 0
      seen_names = {}
      loose_edges = []
      # Colour/texture facts are looked up per face; resolve each material
      # once per push instead (fresh push = fresh cache, so edits show up).
      @mat_cache = {}

      selection.each do |entity|
        if gh_generated?(entity)
          skipped_sync += 1
          next
        end

        # Directly selected edges have no name of their own in SketchUp, so
        # one object per edge would produce "Edge", "Edge_2" ... hundreds of
        # times. Collect them first and emit a single chained wireframe.
        if entity.is_a?(Sketchup::Edge)
          loose_edges << entity unless entity.hidden?
          next
        end

        node = build_node(entity, Geom::Transformation.new, nil,
                          entity_name(entity), seen_names, budget, edge_budget, true)
        objects << node if node
      end

      unless loose_edges.empty?
        local = {}
        loose_edges.each do |edge|
          add_edge(edge, Geom::Transformation.new, nil, 'Edges', local, edge_budget)
        end
        node = node_from_buckets(unique_name('Edges', seen_names), 'edges', local)
        if node
          # One synthetic id for the whole run: the next hand-picked edge
          # selection replaces this wireframe instead of piling up copies.
          node[:uid] = 'loose_edges'
          objects << node
        end
      end

      return nil if objects.empty?

      totals = node_stats(objects)
      hierarchy = hierarchy_stats(objects)

      # World-space bounds of the whole selection. The Rhino side uses the
      # centre of this box as the anchor when the user asks for auto-align,
      # so it must be in millimetres like everything else.  Component nodes
      # carry definition-local coordinates now, so their payload points are
      # not world positions any more - ask SketchUp for the selection bounds.
      bbox = selection_bbox(selection)

      {
        revision: (Time.now.to_f * 1000).to_i,
        units: 'mm',
        layer: LAYER_NAME,
        source: model.path.to_s,
        bbox: bbox,
        stats: {
          objects: totals[:objects],
          nodes: totals[:nodes],
          faces: totals[:faces],
          curves: totals[:curves],
          edges: edge_budget[0],
          vertices: totals[:vertices],
          skipped_gh: skipped_sync,
          groups: hierarchy[:groups],
          components: hierarchy[:components],
          definitions: hierarchy[:definitions],
          truncated: budget[0] > MAX_FACES || edge_budget[0] > MAX_EDGES
        },
        objects: objects
      }
    end

    def node_stats(nodes)
      stats = { objects: 0, nodes: 0, faces: 0, curves: 0, vertices: 0 }
      stack = nodes.dup
      until stack.empty?
        node = stack.pop
        stats[:nodes] += 1
        (node[:parts] || []).each do |part|
          stats[:objects] += 1
          stats[:faces] += (part[:faces] || []).size
          stats[:curves] += (part[:curves] || []).size
          stats[:vertices] += (part[:vertices] || []).size
        end
        stack.concat(node[:children]) if node[:children]
      end
      stats
    end

    # Groups / components in the exported tree: how many of each, and how many
    # distinct component definitions (Rhino block definitions) they need.
    def hierarchy_stats(nodes)
      stats = { groups: 0, components: 0, definitions: 0 }
      defs = {}
      stack = nodes.dup
      until stack.empty?
        node = stack.pop
        case node[:kind]
        when 'group' then stats[:groups] += 1
        when 'component'
          stats[:components] += 1
          key = node[:definition_uid] || node[:definition]
          defs[key] = true if key
        end
        stack.concat(node[:children]) if node[:children]
      end
      stats[:definitions] = defs.size
      stats
    end

    # World-space bounds (mm) of the selection, taken from SketchUp itself.
    def selection_bbox(selection)
      lo = [nil, nil, nil]
      hi = [nil, nil, nil]
      selection.each do |entity|
        b = entity.bounds
        next unless b
        [b.min, b.max].each do |p|
          v = [p.x.to_mm, p.y.to_mm, p.z.to_mm]
          3.times do |i|
            lo[i] = v[i] if lo[i].nil? || v[i] < lo[i]
            hi[i] = v[i] if hi[i].nil? || v[i] > hi[i]
          end
        end
      end
      lo[0].nil? ? nil : { min: lo, max: hi }
    rescue StandardError
      nil
    end

    # A group created by the forward bridge must never travel back, or the two
    # directions feed each other forever.
    def gh_generated?(entity)
      node = entity
      depth = 0
      while node && depth < 12
        if node.respond_to?(:get_attribute) && node.get_attribute(ROOT_ATTR, 'root') == true
          return true
        end
        node = node.respond_to?(:parent) ? node.parent : nil
        depth += 1
        break if node.is_a?(Sketchup::Model)
      end
      false
    rescue StandardError
      false
    end

    def entity_kind(entity)
      case entity
      when Sketchup::ComponentInstance then 'component'
      when Sketchup::Group then 'group'
      when Sketchup::Face then 'face'
      when Sketchup::Edge then 'edge'
      else entity.class.name.split('::').last.to_s.downcase
      end
    rescue StandardError
      'object'
    end

    # Stable id of a SketchUp drawing element (group / component instance /
    # face / edge), used by the Rhino side to recognise "this is the same
    # thing pushed again": re-pushing replaces the old copy there, while an
    # entity that was pushed in an earlier selection is left untouched.
    def entity_uid(entity)
      begin
        return entity.persistent_id.to_i
      rescue StandardError
      end
      begin
        return entity.entityID.to_i
      rescue StandardError
      end
      nil
    end

    def definition_name(definition)
      return 'Component' unless definition
      name = definition.name.to_s.strip
      name.empty? ? 'Component' : name
    rescue StandardError
      'Component'
    end

    # Identity of a component definition shared by all of its instances.  The
    # Rhino side keys block definitions on this, so several SketchUp instances
    # of the same definition collapse into one Rhino block with many inserts.
    def definition_uid(definition)
      return nil unless definition
      begin
        pid = definition.persistent_id
        return "pid:#{pid.to_i}" unless pid.nil?
      rescue StandardError
      end
      "name:#{definition_name(definition)}"
    end

    # SketchUp placement -> column-major 16-number matrix in millimetres.
    # Geom::Transformation#to_a is [xaxis(4), yaxis(4), zaxis(4), origin(4)];
    # SketchUp keeps coordinates in inches internally, so only the origin
    # needs the x25.4 conversion - the axes are direction vectors.
    def transform_array(tr)
      return nil unless tr
      a = tr.to_a
      return nil if a.nil? || a.size < 16
      out = []
      12.times { |i| out << a[i].to_f }
      out << (a[12].to_f * 25.4)
      out << (a[13].to_f * 25.4)
      out << (a[14].to_f * 25.4)
      out << 1.0
      out
    rescue StandardError
      nil
    end

    # A group keeps its instance name; anonymous groups and components fall
    # back to the definition name ("组#104", "Car 015"), which is what
    # SketchUp shows in the outliner anyway.
    def entity_name(entity)
      case entity
      when Sketchup::ComponentInstance, Sketchup::Group
        own = entity.name.to_s.strip
        return own unless own.empty?
        definition_name = entity.definition.name.to_s.strip
        return definition_name unless definition_name.empty?
        entity.is_a?(Sketchup::Group) ? 'Group' : 'Component'
      when Sketchup::Face
        'Face'
      when Sketchup::Edge
        'Edge'
      else
        entity.class.name.split('::').last.to_s
      end
    rescue StandardError
      'SU_Object'
    end

    # Several instances of the same component share a definition name, so the
    # second one becomes "Car 015_2" instead of silently overwriting.
    def unique_name(base, seen)
      base = 'SU_Object' if base.to_s.strip.empty?
      name = base
      i = 1
      while seen[name]
        i += 1
        name = "#{base}_#{i}"
      end
      seen[name] = true
      name
    end

    # Walks one selected entity and returns its hierarchy node:
    #   { name:, kind:, parts: [ { color:, vertices:, faces:, curves: } ],
    #     children: [ node, ... ] }
    #
    # Every SketchUp group / component instance becomes one node, so the
    # nesting survives the trip to Rhino instead of being flattened into the
    # top-level group's mesh. Faces directly owned by a container stay merged
    # (per material) into that container's own parts; nested groups and
    # component instances become children with their own geometry.
    def build_node(entity, tr, mat, base, seen, budget, edge_budget, direct)
      return nil if budget[0] > MAX_FACES

      case entity
      when Sketchup::Face
        name = unique_name(base, seen)
        buckets = {}
        add_face(entity, tr, entity.material || mat, name, buckets)
        budget[0] += 1
        node = node_from_buckets(name, 'face', buckets)
        node[:uid] = entity_uid(entity) if node
        return node

      when Sketchup::Edge
        # A directly selected edge always travels (the user pointed at it);
        # inside a group only visible wireframe edges do, because the faces
        # already carry their own borders and hidden lines are not on screen.
        return nil unless direct || (!entity.hidden? && entity.faces.empty?)
        return nil if edge_budget[0] > MAX_EDGES
        name = unique_name(base, seen)
        buckets = {}
        add_edge(entity, tr, mat, name, buckets, edge_budget)
        node = node_from_buckets(name, 'edge', buckets)
        node[:uid] = entity_uid(entity) if node
        return node

      when Sketchup::Group, Sketchup::ComponentInstance
        return nil if entity.hidden?

        name = unique_name(base, seen)
        component = entity.is_a?(Sketchup::ComponentInstance)
        # Groups travel in world coordinates and become Rhino groups.
        # Components travel in *definition-local* coordinates plus a placement
        # matrix, so Rhino builds ONE block definition per SketchUp component
        # definition and places instances of it.  Resetting the accumulator to
        # identity for a component keeps everything inside it (faces, nested
        # groups, nested components) expressed in that definition's own frame;
        # the placement exported on the node maps it back to the parent frame.
        inner = component ? Geom::Transformation.new : (tr * entity.transformation)
        own_mat = entity.material || mat
        own = {}
        node = { name: name, kind: entity_kind(entity), uid: entity_uid(entity),
                 parts: [], children: [] }
        if component
          definition = entity.definition
          node[:definition] = definition_name(definition)
          node[:definition_uid] = definition_uid(definition)
          node[:transform] = transform_array(tr * entity.transformation)
        end
        children_seen = {}

        list = entity.is_a?(Sketchup::Group) ? entity.entities : entity.definition.entities
        list.each do |child|
          case child
          when Sketchup::Face
            add_face(child, inner, child.material || own_mat, name, own)
            budget[0] += 1
          when Sketchup::Edge
            # Sketchup::Edge has no #material - it inherits from its container.
            if !child.hidden? && child.faces.empty? && edge_budget[0] <= MAX_EDGES
              add_edge(child, inner, own_mat, name, own, edge_budget)
            end
          when Sketchup::Group, Sketchup::ComponentInstance
            child_node = build_node(child, inner, own_mat, entity_name(child),
                                    children_seen, budget, edge_budget, false)
            node[:children] << child_node if child_node
          end
          break if budget[0] > MAX_FACES
        end

        node[:parts] = parts_from_buckets(own)
        return nil if node[:parts].empty? && node[:children].empty?
        return node
      end

      nil
    rescue StandardError => e
      puts "SU->GH collect skip: #{e.class}: #{e.message}"
      nil
    end

    def parts_from_buckets(buckets)
      parts = []
      buckets.each_value do |b|
        b[:curves] = chain_segments(b.delete(:segs) || [])
        next if b[:faces].empty? && b[:curves].empty?

        parts << {
          color: b[:color],
          material: b[:material],
          alpha: b[:alpha],
          texture: b[:texture],
          vertices: b[:vertices],
          faces: b[:faces],
          curves: b[:curves]
        }
      end
      parts
    end

    def node_from_buckets(name, kind, buckets)
      parts = parts_from_buckets(buckets)
      return nil if parts.empty?
      { name: name, kind: kind, parts: parts, children: [] }
    end

    def bucket_for(name, material, buckets)
      info = material_info(material)
      # Keep one bucket per selected entity *and* per material: keying on the
      # colour alone merged every same-coloured object in the selection into a
      # single mesh under whichever name happened to come first.
      key = "#{name}|#{info[:key]}"
      buckets[key] ||= {
        name: name,
        color: info[:color],
        material: info[:name],
        alpha: info[:alpha],
        texture: info[:texture],
        vertices: [],
        faces: [],
        curves: [],
        segs: [],
        polygons: 0,
        index: {}
      }
    end

    # Material facts that travel with a bucket to Rhino.  Rhino's Rendered
    # mode ignores ObjectColor, so without these every pushed mesh renders
    # white; the importer turns them into real Rhino materials.
    def material_info(material)
      unless material
        return { color: [200, 200, 200], name: '', alpha: 255,
                 texture: nil, key: 'default' }
      end

      @mat_cache ||= {}
      cached = @mat_cache[material.object_id]
      return cached if cached

      rgb = material.color.to_a
      color = [rgb[0].to_i, rgb[1].to_i, rgb[2].to_i]
      color = [200, 200, 200] if color.size < 3

      alpha = 255
      begin
        a = material.alpha.to_f
        # SketchUp alpha is opacity 0..1; Rhino wants transparency 1 - alpha.
        if a >= 0.0
          alpha = (a * 255.0).round
          alpha = 0 if alpha < 0
          alpha = 255 if alpha > 255
        end
      rescue StandardError
        alpha = 255
      end

      name = ''
      begin
        name = material.display_name.to_s.strip
      rescue StandardError
        name = ''
      end
      name = material.name.to_s.strip if name.empty?

      texture = export_texture(material)
      key = "#{name}|#{color.join('_')}|#{alpha}|#{texture}"
      info = { color: color, name: name, alpha: alpha, texture: texture, key: key }
      @mat_cache[material.object_id] = info
      info
    rescue StandardError
      { color: [200, 200, 200], name: '', alpha: 255,
        texture: nil, key: 'default' }
    end

    # Textures live inside the .skm or the .skp, so each one is written once
    # to a stable PNG/JPG that the Rhino side can point its material at.
    def export_texture(material)
      tex = material.texture
      return nil unless tex
      width = tex.image_width.to_i
      height = tex.image_height.to_i
      return nil if width <= 0 || height <= 0

      dir = File.join(Dir.home, 'gh_sync_textures')
      Dir.mkdir(dir) unless File.directory?(dir)
      source = File.basename(tex.filename.to_s)
      source = 'texture' if source.empty?
      ext = File.extname(source)
      ext = '.png' if ext.empty?
      stem = File.basename(source, ext)
      safe = material.name.to_s.gsub(/[^0-9A-Za-z._-]+/, '_')
      safe = 'mat' if safe.empty?
      path = File.join(dir, "#{safe}_#{stem}_#{width}x#{height}#{ext}")
      tex.write(path, true) unless File.exist?(path)
      path
    rescue StandardError => e
      puts "SU->GH texture skip: #{e.message}"
      nil
    end

    def add_edge(edge, tr, material, name, buckets, edge_budget)
      bucket = bucket_for(name, material, buckets)
      a = edge.start.position.transform(tr)
      b = edge.end.position.transform(tr)
      # Same inch -> mm conversion as the faces; SketchUp never stores model
      # units internally.
      bucket[:segs] << [
        [a.x.to_mm.round(2), a.y.to_mm.round(2), a.z.to_mm.round(2)],
        [b.x.to_mm.round(2), b.y.to_mm.round(2), b.z.to_mm.round(2)]
      ]
      edge_budget[0] += 1
    rescue StandardError => e
      puts "SU->GH edge skip: #{e.message}"
    end

    # Turn loose segments into polylines so Rhino receives curves instead of a
    # pile of two-point lines. Endpoints are welded at 0.1 mm, the same
    # tolerance the faces use. Walking stops at any node with a degree other
    # than 2, so branches split into separate curves instead of being forced
    # into one polyline.
    def chain_segments(segs)
      return [] if segs.empty?

      points = {}
      adjacent = Hash.new { |h, k| h[k] = [] }
      edges = []
      segs.each do |seg|
        a = vertex_key(seg[0])
        b = vertex_key(seg[1])
        points[a] ||= seg[0]
        points[b] ||= seg[1]
        next if a == b   # zero-length edge

        i = edges.size
        edges << [a, b, false]
        adjacent[a] << i
        adjacent[b] << i
      end
      return [] if edges.empty?

      curves = []
      edges.each_index do |i|
        next if edges[i][2]

        edges[i][2] = true
        seq = [edges[i][0], edges[i][1]]

        loop do
          cur = seq.last
          break unless adjacent[cur].size == 2

          pick = adjacent[cur].map { |ei| edges[ei] unless edges[ei][2] }.compact.first
          break if pick.nil?

          pick[2] = true
          nxt = pick[0] == cur ? pick[1] : pick[0]
          seq << nxt
          break if nxt == seq.first
        end

        loop do
          cur = seq.first
          break unless adjacent[cur].size == 2

          pick = adjacent[cur].map { |ei| edges[ei] unless edges[ei][2] }.compact.first
          break if pick.nil?

          pick[2] = true
          prv = pick[0] == cur ? pick[1] : pick[0]
          seq.unshift(prv)
          break if prv == seq.last
        end

        curves << { points: seq.map { |k| points[k] }, closed: seq.first == seq.last }
      end
      curves
    end

    def vertex_key(p)
      "#{p[0].round(1)},#{p[1].round(1)},#{p[2].round(1)}"
    end

    def add_face(face, tr, material, name, buckets)
      bucket = bucket_for(name, material, buckets)

      mesh = face.mesh(0)
      points = mesh ? mesh.points : nil
      polygons = mesh ? mesh.polygons : nil

      # polygon_at() returns nil on this SketchUp build, and PolygonMesh#polygons
      # hands back vertex indices that are 1-based here. Detect the base rather
      # than trusting either convention, and fall back to the face's own loop
      # when the mesh gives us nothing.
      if polygons.nil? || polygons.empty?
        loops = [face.vertices.map(&:position)]
        offset = 0
      else
        # SketchUp marks the LAST vertex of each polygon with a negative index
        # (a legacy Geom::PolygonMesh convention), so [-1, 2, 3] really means
        # vertices 1, 2, 3. Feeding -1 straight into points[] reads from the
        # end of the Ruby array instead and shreds every face.
        min_index = polygons.flatten.map { |x| x.to_i.abs }.min
        offset = (min_index == 0) ? 0 : 1
        loops = polygons
      end

      loops.each do |local|
        next if local.nil? || local.size < 3

        idx = []
        local.each do |entry|
          p = if entry.is_a?(Geom::Point3d)
                entry.transform(tr)
              else
                pt = points && points[entry.to_i.abs - offset]
                next if pt.nil?
                pt.transform(tr)
              end

          # SketchUp stores every coordinate in inches no matter what the model
          # units say, so raw x/y/z must be converted. Without this the whole
          # selection arrived 25.4x too small, and the 0.1mm weld below turned
          # into a 2.54mm weld that collapsed every small face.
          mx = p.x.to_mm
          my = p.y.to_mm
          mz = p.z.to_mm

          # Weld at the same precision the vertex is written with, otherwise
          # two points round to one position but keep separate keys.
          key3 = "#{mx.round(1)},#{my.round(1)},#{mz.round(1)}"
          found = bucket[:index][key3]
          unless found
            found = bucket[:vertices].size
            bucket[:index][key3] = found
            bucket[:vertices] << [mx.round(2), my.round(2), mz.round(2)]
          end
          idx << found
        end
        next if idx.size < 3 || idx.uniq.size < 3

        # SketchUp faces are n-gons and Rhino meshes are triangles. A fan from
        # vertex 0 is only correct for convex outlines - on a concave face the
        # triangles flip outside the polygon and overlap each other, which is
        # exactly the "shredded faces" that showed up in Rhino.
        if idx.size == 3
          bucket[:faces] << [idx[0], idx[1], idx[2]]
        else
          pts = idx.map { |k| bucket[:vertices][k] }
          triangulate(pts).each do |tri|
            a = idx[tri[0]]
            b = idx[tri[1]]
            c = idx[tri[2]]
            next if a == b || b == c || a == c

            bucket[:faces] << [a, b, c]
          end
        end
        bucket[:polygons] += 1
      end
    end

    # Ear clipping on the plane of the polygon. Returns index triples into
    # +pts+ (which are [x, y, z] arrays in mm).
    def triangulate(pts)
      n = pts.size
      return [[0, 1, 2]] if n == 3

      # Newell normal picks the plane without trusting point order.
      nx = ny = nz = 0.0
      n.times do |i|
        a = pts[i]
        b = pts[(i + 1) % n]
        nx += (a[1] - b[1]) * (a[2] + b[2])
        ny += (a[2] - b[2]) * (a[0] + b[0])
        nz += (a[0] - b[0]) * (a[1] + b[1])
      end

      ax = nx.abs
      ay = ny.abs
      az = nz.abs
      if az >= ax && az >= ay
        u = 0
        v = 1
      elsif ax >= ay
        u = 1
        v = 2
      else
        u = 2
        v = 0
      end

      flat = pts.map { |p| [p[u], p[v]] }

      area = 0.0
      n.times do |i|
        a = flat[i]
        b = flat[(i + 1) % n]
        area += a[0] * b[1] - b[0] * a[1]
      end

      # Work counter-clockwise so "convex" always means a positive cross.
      order = (0...n).to_a
      order.reverse! if area < 0
      rorder = order.reverse

      tris = []
      guard = 0
      while order.size > 3 && guard < 4096
        guard += 1
        clipped = false
        order.size.times do |i|
          i0 = order[(i - 1) % order.size]
          i1 = order[i]
          i2 = order[(i + 1) % order.size]
          next unless ear?(flat, order, i0, i1, i2)

          tris << [i0, i1, i2]
          order.delete_at(i)
          clipped = true
          break
        end
        break unless clipped
      end

      if order.size == 3
        tris << [order[0], order[1], order[2]]
      elsif tris.empty?
        # Self-intersecting or degenerate outline: a fan at least keeps the
        # surface closed, which beats dropping the face entirely.
        rorder.each_cons(3) { |a, b, c| tris << [a, b, c] }
      end
      tris
    end

    def ear?(flat, order, i0, i1, i2)
      a = flat[i0]
      b = flat[i1]
      c = flat[i2]
      return false if cross(a, b, c) <= 1e-9   # reflex or collinear

      order.each do |j|
        next if j == i0 || j == i1 || j == i2

        return false if inside?(flat[j], a, b, c)
      end
      true
    end

    def cross(o, a, b)
      (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    end

    def inside?(p, a, b, c)
      cross(a, b, p) >= 0 && cross(b, c, p) >= 0 && cross(c, a, p) >= 0
    end

    def write_payload(payload)
      tmp = path + '.tmp'
      File.open(tmp, 'wb') { |f| f.write(JSON.generate(payload)) }

      last = nil
      8.times do
        begin
          File.delete(path) if File.exist?(path)
          File.rename(tmp, path)
          return true
        rescue StandardError => e
          last = e
          sleep 0.01
        end
      end

      File.open(path, 'wb') { |f| f.write(JSON.generate(payload)) }
      File.delete(tmp) if File.exist?(tmp)
      true
    rescue StandardError => e
      @last_error = "#{last || e}"
      false
    end

    # ------------------------------------------------------------------ #
    # watcher
    # ------------------------------------------------------------------ #

    def start_watch(quiet = false)
      if @watching
        UI.messagebox('选区同步已经在监听。') unless quiet
        return
      end
      @watching = true
      @last_sig = signature

      # Keep the timer id: reloading the file leaves the old timer running in
      # the background otherwise, so every reload used to leak one ticker.
      @timer_id = UI.start_timer(POLL_INTERVAL, true) do
        next unless @watching
        begin
          sig = signature
          next if sig.nil? || sig == @last_sig
          @last_sig = sig
          push(true) unless Sketchup.active_model.selection.empty?
        rescue StandardError => e
          @last_error = "#{e.class}: #{e.message}"
        end
      end

      unless quiet
        UI.messagebox("已开始监听选区：选中或移动物体会自动推到 Rhino 图层 #{LAYER_NAME}。")
      end
      true
    end

    def stop_watch(quiet = false)
      @watching = false
      if @timer_id
        UI.stop_timer(@timer_id)
        @timer_id = nil
      end
      UI.messagebox('选区同步已停止。') unless quiet
      true
    end

    def toggle_watch
      @watching ? stop_watch : start_watch
    end
  end
end
