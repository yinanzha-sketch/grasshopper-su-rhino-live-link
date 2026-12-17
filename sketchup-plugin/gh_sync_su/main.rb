require 'sketchup.rb'
require_relative 'server'
require_relative 'selection_push'

module GHSyncSU
  unless file_loaded?(__FILE__)
    GHSyncSU::Server.ensure_menu
    file_loaded(__FILE__)
  end
end
