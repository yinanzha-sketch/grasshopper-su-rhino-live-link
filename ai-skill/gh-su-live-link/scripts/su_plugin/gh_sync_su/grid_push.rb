require 'sketchup.rb'
require 'json'

# SketchUp -> Rhino axis grid export (the front step of the link).
#
# Before any model geometry travels to Rhino, the axis grid is sent over on
# its own: Rhino compares it with its own local grid, solves the placement
# transform and stores it as the calibration used by every later push.
# Nothing here changes model coordinates - the grid lines are only read.
module GHSyncSU
  module GridPush
    extend self

    PATH_NAME = 'gh_sync_grid.json'
    RESULT_NAME = 'gh_sync_grid_result.json'
    KEYWORDS = ['轴网', '轴網', '轴线', '軸線', 'axis', 'axes', 'grid', 'gridline'].freeze
    MIN_SEGMENT = 1.0   # mm, shorter edges are drafting ticks, not axis lines
    MAX_DEPTH = 8

    attr_reader :last_segments, :last_origin, :last_error

    def path
      File.join(Dir.home, PATH_NAME)
    end

    def result_path
      File.join(Dir.home, RESULT_NAME)
    end

    def status
      { segments: @last_segments.to_i, origin: @last_origin.to_s,
        error: @last_error, exists: File.exist?(path) }
    end

    # ------------------------------------------------------------------ #
    # export
    # ------------------------------------------------------------------ #

    def push(quiet = true)
      model = Sketchup.active_model
      segments, origin = collect_segments(model)
      if segments.empty?
        @last_error = 'no grid lines found'
        unless quiet
          UI.messagebox("没找到轴网。\n把轴网线放在名字含「轴网 / AXIS / GRID」的图层或组里，或先选中轴网线再试。")
        end
        return nil
      end

      payload = {
        kind: 'grid',
        revision: (Time.now.to_f * 1000).to_i,
        units: 'mm',
        source: model.path.to_s,
        origin: origin,
        segments: segments
      }
      ok = write_payload(payload)
      unless ok
        @last_error = 'could not write grid payload'
        UI.messagebox("轴网文件写入失败：\n#{path}") unless quiet
        return nil
      end

      @last_segments = segments.size
      @last_origin = origin
      @last_error = nil

      unless quiet
        UI.messagebox("已导出轴网：#{segments.size} 条线段（#{origin}）\n→ #{path}\n\n" \
                      "Rhino 收到后会自动与本地轴网比对并确定定位原则；完成后点「校准」查看结果。")
      end
      { segments: segments.size, origin: origin, path: path }
    rescue StandardError => e
      @last_error = "#{e.class}: #{e.message}"
      puts "GhSuLink grid push error: #{e.message}"
      puts e.backtrace.join("\n")
      nil
    end

    def collect_segments(model)
      out = []
      notes = []
      return [[], ''] unless model

      scan(model.entities, Geom::Transformation.new, out, notes, 0)
      if out.empty?
        model.selection.each do |entity|
          collect_edges_of(entity, out)
        end
        notes << 'selection' unless out.empty?
      end
      [out, notes.uniq.join(' + ')]
    end

    def scan(entities, tr, out, notes, depth)
      return if depth > MAX_DEPTH
      entities.each do |entity|
        next if hidden?(entity)
        case entity
        when Sketchup::Edge
          layer = layer_name_of(entity)
          if keyword?(layer)
            add_segment(entity, tr, out)
            notes << "tag:#{layer}"
          end
        when Sketchup::Group
          if matches?(entity)
            collect_edges(entity.entities, tr * entity.transformation, out)
            notes << "group:#{display_name(entity)}"
          else
            scan(entity.entities, tr * entity.transformation, out, notes, depth + 1)
          end
        when Sketchup::ComponentInstance
          if matches?(entity)
            collect_edges(entity.definition.entities, tr * entity.transformation, out)
            notes << "component:#{display_name(entity)}"
          else
            scan(entity.definition.entities, tr * entity.transformation, out, notes, depth + 1)
          end
        end
      end
    end

    def collect_edges_of(entity, out)
      case entity
      when Sketchup::Edge
        add_segment(entity, Geom::Transformation.new, out)
      when Sketchup::Group
        collect_edges(entity.entities, entity.transformation, out)
      when Sketchup::ComponentInstance
        collect_edges(entity.definition.entities, entity.transformation, out)
      end
    end

    def collect_edges(entities, tr, out)
      entities.each do |child|
        next if hidden?(child)
        case child
        when Sketchup::Edge
          add_segment(child, tr, out)
        when Sketchup::Group
          collect_edges(child.entities, tr * child.transformation, out)
        when Sketchup::ComponentInstance
          collect_edges(child.definition.entities, tr * child.transformation, out)
        end
      end
    end

    def matches?(entity)
      return true if keyword?(layer_name_of(entity))
      return true if keyword?(entity.name)
      if entity.is_a?(Sketchup::ComponentInstance)
        definition = entity.definition
        return true if definition && keyword?(definition.name)
      end
      false
    rescue StandardError
      false
    end

    def keyword?(name)
      text = name.to_s.downcase
      return false if text.empty?
      KEYWORDS.any? { |k| text.include?(k) }
    end

    def display_name(entity)
      own = entity.name.to_s.strip
      return own unless own.empty?
      if entity.is_a?(Sketchup::ComponentInstance) && entity.definition
        return entity.definition.name.to_s
      end
      entity.is_a?(Sketchup::Group) ? 'Group' : 'Component'
    rescue StandardError
      'object'
    end

    def layer_name_of(entity)
      entity.layer ? entity.layer.name.to_s : ''
    rescue StandardError
      ''
    end

    def hidden?(entity)
      entity.respond_to?(:hidden?) && entity.hidden?
    rescue StandardError
      false
    end

    def add_segment(edge, tr, out)
      a = edge.start.position.transform(tr)
      b = edge.end.position.transform(tr)
      p0 = [a.x.to_mm.round(2), a.y.to_mm.round(2), a.z.to_mm.round(2)]
      p1 = [b.x.to_mm.round(2), b.y.to_mm.round(2), b.z.to_mm.round(2)]
      dx = p1[0] - p0[0]
      dy = p1[1] - p0[1]
      dz = p1[2] - p0[2]
      return if Math.sqrt(dx * dx + dy * dy + dz * dz) < MIN_SEGMENT
      out << [p0, p1]
    rescue StandardError
      nil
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
    # result written back by Rhino
    # ------------------------------------------------------------------ #

    def result_report
      unless File.exist?(result_path)
        return '轴网对位：尚未比对（点工具栏「轴网对位」导出轴网，Rhino 会自动与本地轴网比对）'
      end
      data = begin
        JSON.parse(File.read(result_path))
      rescue StandardError
        nil
      end
      return '轴网对位：结果文件无法解析' unless data.is_a?(Hash)

      if data['ok']
        lines = ["轴网对位：通过  RMS #{format('%.2f', data['rms'].to_f)} mm，最大 #{format('%.2f', data['max'].to_f)} mm"]
        lines << format('             dx=%.1f dy=%.1f dz=%.1f rot=%.2f° scale=%.6f  (%d 个交点)',
                        data['dx'].to_f, data['dy'].to_f, data['dz'].to_f,
                        data['rot'].to_f * 180.0 / Math::PI, data['scale'].to_f, data['points'].to_i)
        lines << "             时间 #{data['time']}" if data['time']
        lines.join("\n")
      else
        lines = ['轴网对位：失败']
        lines << "             #{data['message'] || data['error']}"
        lines << '             请检查 Rhino 本地轴网图层（名字含 轴网/AXIS/GRID），再重新点「轴网对位」'
        lines.join("\n")
      end
    rescue StandardError => e
      "轴网对位：读取结果失败（#{e.message}）"
    end
  end
end
