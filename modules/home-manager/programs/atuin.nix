{ config, lib, pkgs, ... }:

let
  cfg = config.ddd.programs.atuin;
  uuid = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";

in
{
  options.ddd.programs.atuin.enable = lib.mkEnableOption "atuin";

  config = lib.mkIf cfg.enable {
    programs.atuin = {
      enable = true;

      flags = [
        "--disable-up-arrow"
      ];

      settings = {
        sync_address = "https://atuin.ddden.dev";
        key_path = config.sops.secrets."atuin/key".path;
        inline_height = 20;
        sync.records = true;
        history_filter = [
          ''^(\S*/)?(claude|codex|opencode|pi)\s.*${uuid}''
          ''^(\S*/)?omp\s.*--(resume|session)[= ]\S*/\.omp/agent/sessions/''
          ''(^|[\s=:'"<>])(/private)?/(tmp|var/folders)/''
        ];
      };
    };

    sops.secrets."atuin/key" = { };
  };
}
