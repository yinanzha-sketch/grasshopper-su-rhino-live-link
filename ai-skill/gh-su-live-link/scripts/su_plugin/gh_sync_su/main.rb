require 'sketchup.rb'
require_relative 'server'
require_relative 'selection_push'
require_relative 'grid_push'
require_relative 'toolbar'

module GHSyncSU
  unless file_loaded?(__FILE__)
    GHSyncSU::Server.ensure_menu
    GHSyncSU::Toolbar.ensure_toolbar
    file_loaded(__FILE__)
  end
end
