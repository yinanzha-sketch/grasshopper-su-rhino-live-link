require 'sketchup.rb'
require 'json'
require_relative 'server'
require_relative 'selection_push'
require_relative 'grid_push'

# SketchUp half of the GhSuLink toolbar.
#
# Mirrors the Rhino GhSuLink toolbar: same eight icons in the same order,
# each wired to the SketchUp side of the link (payload file watcher,
# selection exporter, calibration report, material memory).
module GHSyncSU
  module Toolbar
    extend self

    TOOLBAR_NAME = 'GhSuLink'.freeze
    ICON_DIR = File.join(__dir__, 'icons').freeze
    ALIGN_PATH = File.join(Dir.home, 'gh_sync_align.json').freeze
    ALIGN_HINT = '在 Rhino 里输入 SuLinkAlign（或运行 align_su.py）重新校准'.freeze

    # icon key, command name, caption, tooltip
    BUTTONS = [
      ['status', 'GhSuLinkStatus', '状态',
       '查看 SU 侧联动状态（GH / Rhino → SU 文件监听、SU → Rhino 选区监听、坐标校准）'],
      ['align', 'GhSuLinkAlign', '校准',
       '查看 SU / Rhino 坐标偏移是否过期（校准在 Rhino 侧完成）'],
      ['grid', 'GhSuLinkGrid', '轴网对位',
       '先发轴网去 Rhino：Rhino 与本地轴网比对、确定定位原则，之后再推送具体模型'],
      ['rhino_push', 'GhSuLinkImportNow', 'Rhino → SU',
       '立即把最近一次推送（Rhino / GH → SU）导入当前模型'],
      ['gh_push', 'GhSuLinkFileWatch', 'GH → SU',
       '开关文件监听：有新推送（GH / Rhino → SU）时自动导入'],
      ['rhino_live', 'GhSuLinkPushSelection', '推送选区',
       '把 SU 当前选区一次性推去 Rhino 的 SU_Selection 图层（只有点这里或按快捷键才会推）'],
      ['gh_live', 'GhSuLinkRememberMaterials', '材质记忆',
       '记住 SU 材质映射（Remember SU Materials），GH 重新求解后仍保留'],
      ['listen_on', 'GhSuLinkListenOn', '监听 开',
       '可选：开启自动跟随，选区变化就自动推去 Rhino（默认关闭，开启后容易误把点选的东西推过去）'],
      ['listen_off', 'GhSuLinkListenOff', '监听 关',
       '关闭自动跟随，回到手动点「推送选区」才推的模式（默认状态）'],
    ].freeze

    # ------------------------------------------------------------------ #
    # toolbar
    # ------------------------------------------------------------------ #

    def ensure_toolbar
      return @toolbar if @toolbar

      bar = UI::Toolbar.new(TOOLBAR_NAME)
      @commands = BUTTONS.map do |key, name, caption, tip|
        cmd = build_command(key, name, caption, tip)
        bar.add_item(cmd)
        cmd
      end
      @toolbar = bar
      show_on_first_load(bar)
      bar
    rescue StandardError => e
      puts "GhSuLink toolbar failed: #{e.class}: #{e.message}"
      puts e.backtrace.join("\n")
      nil
    end

    def build_command(key, name, caption, tip)
      cmd = UI::Command.new(name) { run_action(key) }
      icon = icon_path(key)
      if icon
        cmd.small_icon = icon
        cmd.large_icon = icon
      end
      cmd.tooltip = tip
      cmd.status_bar_text = "GhSuLink: #{tip}"
      cmd.menu_text = caption
      cmd
    end

    # 24px SVG icons drawn by rhino_plugin/tools/IconGen (--su-icons).
    def icon_path(key)
      path = File.join(ICON_DIR, "#{key}.svg")
      File.exist?(path) ? path : nil
    end

    def show_on_first_load(bar)
      state = bar.get_last_state
      visible = defined?(TB_VISIBLE) ? TB_VISIBLE : 1
      never = defined?(TB_NEVER_SHOWN) ? TB_NEVER_SHOWN : -1
      if state == visible
        bar.restore
      elsif state == never
        bar.show
      end
    rescue StandardError => e
      puts "GhSuLink toolbar show failed: #{e.class}: #{e.message}"
    end

    def run_action(key)
      case key
      when 'status' then show_status
      when 'align' then show_align
      when 'grid' then push_grid
      when 'rhino_push' then import_now
      when 'gh_push' then toggle_file_watch
      when 'rhino_live' then push_selection
      when 'gh_live' then remember_materials
      when 'listen_on' then start_listen
      when 'listen_off' then stop_listen
      end
    rescue StandardError => e
      msg = "#{key} 失败: #{e.class}: #{e.message}"
      puts "GhSuLink: #{msg}"
      puts e.backtrace.join("\n")
      UI.messagebox("GhSuLink: #{msg}")
    end

    # ------------------------------------------------------------------ #
    # button actions
    # ------------------------------------------------------------------ #

    def show_status
      text = status_report
      puts text
      UI.messagebox(text)
    end

    def show_align
      text = align_report
      puts text
      UI.messagebox(text)
    end

    def push_grid
      GHSyncSU::GridPush.push(false)
    end

    def import_now
      GHSyncSU::Server.import_now
    end

    # Auto-import can be served either by the autostart timer (normal case,
    # started at SketchUp launch) or by the legacy Server timer (menu item).
    def file_watch_on?
      auto_on = defined?(GHSyncSUAuto) && GHSyncSUAuto.respond_to?(:watching?) &&
                (GHSyncSUAuto.watching? rescue false)
      server_on = defined?(GHSyncSU::Server) &&
                  GHSyncSU::Server.respond_to?(:watching?) &&
                  (GHSyncSU::Server.watching? rescue false)
      !!(auto_on || server_on)
    end

    def toggle_file_watch
      if file_watch_on?
        if defined?(GHSyncSUAuto) && GHSyncSUAuto.respond_to?(:stop_file_watch)
          GHSyncSUAuto.stop_file_watch
        end
        if defined?(GHSyncSU::Server) && GHSyncSU::Server.respond_to?(:watching?) &&
           GHSyncSU::Server.watching?
          GHSyncSU::Server.stop_watch(true)
        end
        UI.messagebox("GH / Rhino → SU 文件监听已停止。\n新推送不会自动导入，可点「Rhino → SU」手动导入一次。")
      elsif defined?(GHSyncSUAuto) && GHSyncSUAuto.respond_to?(:start_file_watch)
        if GHSyncSUAuto.start_file_watch
          UI.messagebox("GH / Rhino → SU 文件监听已开启。\n有新推送时会自动导入。")
        else
          UI.messagebox('文件监听启动失败：server.rb 未加载。')
        end
      else
        GHSyncSU::Server.start_watch
      end
    end

    def push_selection
      GHSyncSU::SelectionPush.push(false)
    end

    def remember_materials
      GHSyncSU::Server.remember_materials
    end

    def start_listen
      GHSyncSU::SelectionPush.start_watch
    end

    def stop_listen
      GHSyncSU::SelectionPush.stop_watch
    end

    # Convenience: whether the optional auto-follow watcher is running.
    def auto_listen?
      (GHSyncSU::SelectionPush.status[:watching] rescue false)
    end

    # ------------------------------------------------------------------ #
    # reports
    # ------------------------------------------------------------------ #

    def status_report
      lines = ['GhSuLink 状态（SketchUp 侧）', '']

      server = (defined?(GHSyncSU::Server) ? GHSyncSU::Server : nil)
      if server
        on = file_watch_on?
        payload = server.sync_file_path
        lines << "GH/Rhino → SU : 文件监听 #{on ? '开' : '关'}"
        lines << "                 #{File.exist?(payload) ? '已有' : '暂无'}推送文件  #{payload}"
      else
        lines << 'GH/Rhino → SU : server.rb 未加载'
      end

      push = (defined?(GHSyncSU::SelectionPush) ? GHSyncSU::SelectionPush : nil)
      if push
        st = push.status
        mode = st[:watching] ? '自动跟随 开（选区变化就推）' : '手动推送（点「推送选区」才推）'
        lines << "SU → Rhino     : #{mode}，已推送 #{st[:pushes].to_i} 次"
        if st[:pushes].to_i > 0
          lines << "                 上次推送 #{st[:faces].to_i} 面 / #{st[:curves].to_i} 条线"
        end
        lines << "                 最近错误 #{st[:error]}" if st[:error]
        lines << "                 #{st[:exists] ? '已有' : '暂无'}选区文件  #{st[:path]}"
      else
        lines << 'SU → Rhino     : selection_push.rb 未加载'
      end

      lines << ''
      lines << align_report
      lines.join("\n")
    end

    def align_report
      lines = ['GhSuLink 校准（SU → Rhino 坐标偏移）', '']
      data = align_data
      if data.nil?
        lines << "尚未校准：#{ALIGN_PATH} 不存在（dx = dy = dz = 0，scale = 1）"
        lines << ALIGN_HINT
        lines << ''
        lines << grid_note
        return lines.join("\n")
      end

      dx = data['dx'].to_f
      dy = data['dy'].to_f
      dz = data['dz'].to_f
      rot = data['rot'].to_f
      scale = data['scale'].to_f
      scale = 1.0 if scale.zero?
      identity = dx.abs < 1e-9 && dy.abs < 1e-9 && dz.abs < 1e-9 &&
                 rot.abs < 1e-12 && (scale - 1.0).abs < 1e-12

      lines << format('dx=%.3f  dy=%.3f  dz=%.3f  rot=%.4f rad  scale=%.6f',
                      dx, dy, dz, rot, scale)
      lines << "状态：#{identity ? 'identity（无偏移）' : '已保存偏移'}  #{ALIGN_PATH}"
      if data['method'].to_s == 'grid'
        lines << format('来源：轴网对位（本次对位 RMS %.2f mm，最大 %.2f mm，%d 个交点）',
                        data['grid_rms'].to_f, data['grid_max'].to_f, data['grid_points'].to_i)
      end
      source = data['source'].to_s
      lines << "校准来源：#{source}" unless source.strip.empty?

      saved = norm_path(source)
      current = norm_path(current_model_path)
      if !saved.empty? && !current.empty? && saved != current
        lines << '! 这份偏移是为另一个 .skp 校准的（当前模型不同），可能已经过期。'
      end
      lines << ''
      lines << grid_note
      lines << ALIGN_HINT
      lines.join("\n")
    end

    def grid_note
      return GHSyncSU::GridPush.result_report if defined?(GHSyncSU::GridPush)
      '轴网对位：grid_push.rb 未加载'
    rescue StandardError => e
      "轴网对位：读取结果失败（#{e.message}）"
    end

    # ------------------------------------------------------------------ #
    # helpers
    # ------------------------------------------------------------------ #

    def align_data
      return nil unless File.exist?(ALIGN_PATH)
      data = JSON.parse(File.read(ALIGN_PATH))
      data.is_a?(Hash) ? data : nil
    rescue StandardError
      nil
    end

    def current_model_path
      model = Sketchup.active_model
      model && model.path ? model.path.to_s : ''
    rescue StandardError
      ''
    end

    def norm_path(path)
      path.to_s.tr('\\', '/').strip.downcase
    end
  end
end
