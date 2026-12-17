require 'sketchup.rb'
require 'extensions.rb'

module GHSyncSU
  EXTENSION_NAME = 'GH Sync SU'.freeze
  EXTENSION_VERSION = '0.1.0'.freeze

  unless file_loaded?(__FILE__)
    loader = File.join(File.dirname(__FILE__), 'gh_sync_su', 'main')
    ex = SketchupExtension.new(EXTENSION_NAME, loader)
    ex.description = 'Sync geometry from Grasshopper to SketchUp.'
    ex.version = EXTENSION_VERSION
    ex.creator = 'GH Sync'

    Sketchup.register_extension(ex, true)
    file_loaded(__FILE__)
  end
end