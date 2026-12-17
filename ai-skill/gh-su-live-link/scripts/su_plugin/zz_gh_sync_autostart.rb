require 'sketchup.rb'

# Silent auto-start for the GH Sync file watcher.
# The stock menu item shows a modal messagebox; this starts the same
# polling loop without user interaction, so Rhino can push updates the
# moment SketchUp opens.
module GHSyncSUAuto
  INTERVAL = 0.12
  LOG_PATH = File.join(ENV['TEMP'] || Dir.tmpdir, 'gh_sync_auto.log')

  def self.log(msg)
    File.open(LOG_PATH, 'a') { |f| f.puts("#{Time.now.strftime('%H:%M:%S')} #{msg}") }
  rescue StandardError
    nil
  end

  def self.ensure_loaded
    return true if defined?(GHSyncSU::Server) && GHSyncSU::Server.respond_to?(:check_file_update)

    base = File.join(File.dirname(__FILE__), 'gh_sync_su')
    begin
      require File.join(base, 'server.rb')
    rescue StandardError, LoadError => e
      log("require failed: #{e.class}: #{e.message}")
      load File.join(base, 'server.rb')
    end
    defined?(GHSyncSU::Server) && GHSyncSU::Server.respond_to?(:check_file_update)
  end

  # The extension entry point does not always pull in selection_push.rb,
  # so load it here as well; otherwise SU -> Rhino silently has no exporter.
  def self.ensure_push
    return true if defined?(GHSyncSU::SelectionPush) && GHSyncSU::SelectionPush.respond_to?(:start_watch)

    base = File.join(File.dirname(__FILE__), 'gh_sync_su', 'selection_push.rb')
    begin
      require base
    rescue StandardError, LoadError => e
      log("push require failed: #{e.class}: #{e.message}")
      begin
        load base
      rescue StandardError, LoadError => e2
        log("push load failed: #{e2.class}: #{e2.message}")
      end
    end
    defined?(GHSyncSU::SelectionPush) && GHSyncSU::SelectionPush.respond_to?(:start_watch)
  end

  def self.start_push
    unless ensure_push
      log('selection_push unavailable')
      return false
    end
    st = (GHSyncSU::SelectionPush.status rescue nil)
    return true if st && st[:watching]

    GHSyncSU::SelectionPush.start_watch(true)
    log('selection watch started')
    true
  rescue StandardError => e
    log("start_push failed: #{e.class}: #{e.message}")
    false
  end

  def self.stop
    UI.stop_timer(@timer_id) if @timer_id
    @timer_id = nil
    @started = false
    log('auto-watch stopped')
  end

  def self.start
    return if @started
    ensure_loaded
    start_push
    unless defined?(GHSyncSU::Server) && GHSyncSU::Server.respond_to?(:check_file_update)
      log('sync module unavailable, watcher not started')
      return
    end
    @started = true
    errors = 0
    @timer_id = UI.start_timer(INTERVAL, true) do
      begin
        GHSyncSU::Server.check_file_update if defined?(GHSyncSU::Server)
      rescue StandardError => e
        errors += 1
        log("watch error: #{e.class}: #{e.message}") if errors <= 5
      end
    end
    log("auto-watch started, interval=#{INTERVAL}s")
  end

  def self.restart
    stop
    start_push
    start
  end

  def self.status
    { server: defined?(GHSyncSU::Server) ? true : false,
      push: defined?(GHSyncSU::SelectionPush) ? true : false,
      watch: (GHSyncSU::SelectionPush.status rescue nil),
      auto_started: !!@started }
  end
end

# Delay so the extension loader has finished registering GHSyncSU.
UI.start_timer(2.5, false) { GHSyncSUAuto.start }
