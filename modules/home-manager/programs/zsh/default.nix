{ config, lib, pkgs, ... }:

let cfg = config.ddd.programs.zsh;

in
{
  options.ddd.programs.zsh.enable = lib.mkEnableOption "zsh";

  config = lib.mkIf cfg.enable {
    programs.zsh = {
      enable = true;
      autosuggestion.enable = true;
      enableCompletion = true;
      dotDir = "${config.xdg.configHome}/zsh";

      initContent = lib.mkMerge [
        (lib.mkOrder 900 ''
          source ${pkgs.zsh-powerlevel10k}/share/zsh-powerlevel10k/powerlevel10k.zsh-theme
          source ${./p10k}/.p10k.zsh
        '')
        (''
          ZSH_AUTOSUGGEST_ACCEPT_WIDGETS=(''${ZSH_AUTOSUGGEST_ACCEPT_WIDGETS:#*forward-char})
          ZSH_AUTOSUGGEST_PARTIAL_ACCEPT_WIDGETS+=(forward-char vi-forward-char)
        '' + (lib.optionalString pkgs.stdenv.hostPlatform.isDarwin ''
          # Nix
          if [ -e '/nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh' ]; then
            . '/nix/var/nix/profiles/default/etc/profile.d/nix-daemon.sh'
          fi
          # End Nix

          # Ensure Nix paths are at the front of PATH.
          # macOS path_helper (/etc/zprofile) reorders PATH so /etc/paths entries
          # come first, and nix-daemon.sh's __ETC_PROFILE_NIX_SOURCED guard
          # prevents it from re-prepending in subshells (e.g. tmux panes).
          path=("$HOME/.nix-profile/bin" "/nix/var/nix/profiles/default/bin" $path)
        ''))
      ];

      oh-my-zsh = {
        enable = true;
        plugins = [ "git" "vi-mode" ];
      };

      dirHashes = config.home.bookmarks;
    };
  };
}
