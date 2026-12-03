{ config, lib, pkgs, ... }:

let
  cfg = config.ddd.programs.rclone;

  rclone-config-password = pkgs.writeShellScriptBin "rclone-config-password" ''
    set -eu
    export PATH="${lib.makeBinPath cfg.agePlugins}:$PATH"
    exec ${pkgs.age}/bin/age --decrypt \
      --identity ${lib.escapeShellArg cfg.ageIdentity} \
      ${lib.escapeShellArg cfg.passwordFile}
  '';

  # rclone with the password command set, so that it works from every process
  # and not only from a login shell.
  rclone = pkgs.symlinkJoin {
    name = "rclone-with-config-password-${pkgs.rclone.version}";
    paths = [ pkgs.rclone pkgs.rclone.man ];
    nativeBuildInputs = [ pkgs.makeWrapper ];
    postBuild = ''
      wrapProgram $out/bin/rclone \
        --set-default RCLONE_PASSWORD_COMMAND ${rclone-config-password}/bin/rclone-config-password
    '';
  };

in
{
  options.ddd.programs.rclone = {
    enable = lib.mkEnableOption "rclone with an encrypted config";

    ageIdentity = lib.mkOption {
      type = lib.types.str;
      description = "The age identity file that opens the password file.";
    };

    agePlugins = lib.mkOption {
      type = lib.types.listOf lib.types.package;
      default = [ ];
      description = "The age plugins that the identity needs.";
    };

    passwordFile = lib.mkOption {
      type = lib.types.str;
      default = "${config.xdg.configHome}/rclone/config-password.age";
      description = "The age file that holds the password of the encrypted rclone config.";
    };
  };

  # The rclone config itself is not managed here: rclone writes to it.
  config = lib.mkIf cfg.enable {
    home.packages = [ rclone ];
  };
}
