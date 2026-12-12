{ config, lib, pkgs, ... }:

let
  cfg = config.ddd.programs.zsh;
  isDarwin = pkgs.stdenv.hostPlatform.isDarwin;

in
{
  options.ddd.programs.zsh.enable = lib.mkEnableOption "zsh";

  config = lib.mkIf cfg.enable {
    programs.zsh = {
      enable = true;
      autosuggestion.enable = true;
      enableCompletion = true;
      defaultKeymap = "viins";
      dotDir = "${config.xdg.configHome}/zsh";

      setOptions = [
        "ALWAYS_TO_END"
        "AUTO_CD"
        "AUTO_PUSHD"
        "COMPLETE_IN_WORD"
        "HIST_VERIFY"
        "INTERACTIVE_COMMENTS"
        "LONG_LIST_JOBS"
        "NO_FLOW_CONTROL"
        "PUSHD_IGNORE_DUPS"
        "PUSHD_MINUS"
      ];

      shellAliases = {
        "-" = "cd -";
        la = "ls -lAh";
        ll = "ls -lh";
        ls = if isDarwin then "ls -G" else "ls --color=auto";
      };

      initContent = ''
        ZSH_AUTOSUGGEST_ACCEPT_WIDGETS=(''${ZSH_AUTOSUGGEST_ACCEPT_WIDGETS:#*forward-char})
        ZSH_AUTOSUGGEST_PARTIAL_ACCEPT_WIDGETS+=(forward-char vi-forward-char)

        zstyle ':completion:*' matcher-list 'm:{[:lower:][:upper:]}={[:upper:][:lower:]}' 'r:|=*' 'l:|=* r:|=*'
        zstyle ':completion:*' menu select
        zstyle ':completion:*' list-colors ""

        autoload -Uz edit-command-line up-line-or-beginning-search down-line-or-beginning-search
        zle -N edit-command-line
        zle -N up-line-or-beginning-search
        zle -N down-line-or-beginning-search
        bindkey -M vicmd vv edit-command-line
        bindkey -M viins \
          '^A' beginning-of-line '^E' end-of-line \
          '^P' up-history '^N' down-history \
          '^?' backward-delete-char '^H' backward-delete-char '^W' backward-kill-word
        for keymap in viins vicmd; do
          bindkey -M $keymap \
            '^[[A' up-line-or-beginning-search '^[OA' up-line-or-beginning-search \
            '^[[B' down-line-or-beginning-search '^[OB' down-line-or-beginning-search \
            '^[[H' beginning-of-line '^[[F' end-of-line '^[[3~' delete-char \
            '^[[1;5D' backward-word '^[[1;5C' forward-word '^[[Z' reverse-menu-complete
        done

        take() { mkdir -p -- "$1" && cd -- "$1" }
      '' + lib.optionalString isDarwin ''
        for widget in vi-yank vi-yank-eol vi-yank-whole-line vi-change vi-change-eol vi-change-whole-line \
          vi-kill-line vi-kill-eol vi-backward-kill-word vi-delete vi-delete-char vi-backward-delete-char; do
          eval "_clipboard-$widget() { zle .$widget; print -rn -- \"\$CUTBUFFER\" | pbcopy }"
          zle -N $widget _clipboard-$widget
        done
        for widget in vi-put-before vi-put-after put-replace-selection; do
          eval "_clipboard-$widget() { CUTBUFFER=\"\$(pbpaste)\"; zle .$widget }"
          zle -N $widget _clipboard-$widget
        done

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
      '';

      dirHashes = config.home.bookmarks;
    };
  };
}
