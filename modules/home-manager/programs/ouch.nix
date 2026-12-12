{ config, lib, pkgs, ... }:

let cfg = config.ddd.programs.ouch;

in
{
  options.ddd.programs.ouch.enable = lib.mkEnableOption "ouch";

  config = lib.mkIf cfg.enable {
    home.packages = [ pkgs.ouch ];
  };
}
