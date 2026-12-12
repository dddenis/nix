{ config, lib, ... }:

let cfg = config.ddd.programs.starship;

in
{
  options.ddd.programs.starship.enable = lib.mkEnableOption "starship";

  config = lib.mkIf cfg.enable {
    programs.starship = {
      enable = true;

      settings = lib.recursiveUpdate
        (lib.importTOML ./nerd-font-symbols.toml)
        (lib.importTOML ./no-bold-styles.toml) // {
        palette = "gruvbox_material";
        palettes.gruvbox_material = {
          red = "#ea6962";
          yellow = "#d8a657";
          green = "#a9b665";
          cyan = "#89b482";
          blue = "#7daea3";
          purple = "#d3869b";
          white = "#d4be98";
        };
      };
    };
  };
}
