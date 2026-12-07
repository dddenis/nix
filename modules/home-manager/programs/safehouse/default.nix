{ config, lib, pkgs, inputs, ... }:

let
  cfg = config.ddd.programs.safehouse;

  safehouse = pkgs.stdenvNoCC.mkDerivation {
    pname = "agent-safehouse";
    version = "0.12.0";

    src = pkgs.fetchurl {
      url = "https://github.com/eugene1g/agent-safehouse/releases/download/v0.12.0/safehouse.sh";
      hash = "sha256-YpjkyOjAZovS952Pjaf2BQccCx8VMo8mMwR4Pbb+KCk=";
    };

    dontUnpack = true;

    installPhase = ''
      install -Dm755 $src $out/bin/safehouse
    '';
  };

  safe = pkgs.writeShellScriptBin "safe" ''
    ${builtins.readFile ./presets.sh}
    exec ${safehouse}/bin/safehouse --append-profile="$HOME/.config/safehouse/nix.sb" "''${safehouse_args[@]}" "$@"
  '';

  mkAgentWrapper =
    {
      name,
      command,
      commandArgs ? [ ],
      commandEnv ? [ ],
      safehouseArgs ? [ ],
      herdrSessionRelay ? false,
    }:
    pkgs.writeShellScriptBin name ''
      # Capture only restart-safe options before consuming the original argv.
      # Nested agents belong to their enclosing sandbox, not to the pane launcher.
      if [ -n "''${HERDR_SOCKET_PATH:-}" ] && [ -n "''${HERDR_PANE_ID:-}" ] \
        && [ "''${APP_SANDBOX_CONTAINER_ID:-}" != "agent-safehouse" ]; then
        ${pkgs.python3}/bin/python3 -I -B -c \
          'import sys; sys.path.insert(0, ${builtins.toJSON "${../herdr/restart}"}); from launch import record_main; sys.exit(record_main())' \
          ${lib.escapeShellArg name} ${lib.escapeShellArg "${config.home.profileDirectory}/bin/${name}"} \
          "$$" -- "$@" || true
      fi

      agent_browser_args="--no-sandbox"
      if [ -n "''${AGENT_BROWSER_ARGS:-}" ]; then
        agent_browser_args="$AGENT_BROWSER_ARGS,$agent_browser_args"
      fi

      safehouse_args=(${lib.escapeShellArgs safehouseArgs})
      agent_args=()
      safehouse_uses_full_env=0

      safehouse_has_feature() {
        local feature="$1"
        local expect_features=0
        local safehouse_arg
        local features

        for safehouse_arg in "''${safehouse_args[@]}"; do
          if [ "$expect_features" = 1 ]; then
            case ",$safehouse_arg," in
              *,"$feature",*) return 0 ;;
            esac
            expect_features=0
            continue
          fi

          case "$safehouse_arg" in
            --enable)
              expect_features=1
              ;;
            --enable=*)
              features="''${safehouse_arg#--enable=}"
              case ",$features," in
                *,"$feature",*) return 0 ;;
              esac
              ;;
          esac
        done

        return 1
      }

      for safehouse_arg in "''${safehouse_args[@]}"; do
        if [ "$safehouse_arg" = "--env" ]; then
          safehouse_uses_full_env=1
          break
        fi
      done

      while [ "$#" -gt 0 ]; do
        case "$1" in
          --safehouse)
            shift
            while [ "$#" -gt 0 ]; do
              if [ "$1" = "--" ]; then
                shift
                break
              fi
              if [ "$1" = "--env" ]; then
                safehouse_uses_full_env=1
              fi
              safehouse_args+=("$1")
              shift
            done
            ;;
          *)
            agent_args+=("$1")
            shift
            ;;
        esac
      done

      if safehouse_has_feature docker; then
        safehouse_args+=("--add-dirs-ro=/Applications/OrbStack.app/Contents/MacOS/xbin")
      fi

      if [ "''${APP_SANDBOX_CONTAINER_ID:-}" = "agent-safehouse" ]; then
        export AGENT_BROWSER_ARGS="$agent_browser_args"
        ${lib.optionalString (commandEnv != [ ]) "export ${lib.escapeShellArgs commandEnv}"}
        exec "${command}" ${lib.escapeShellArgs commandArgs} "''${agent_args[@]}"
      fi

      if [ "$safehouse_uses_full_env" != 1 ]; then
        safehouse_args=("--env-pass=TMUX,TMUX_PANE" "''${safehouse_args[@]}")
      fi

      command_env=("AGENT_BROWSER_ARGS=$agent_browser_args" ${lib.escapeShellArgs commandEnv})

      launcher=(${safe}/bin/safe)
      ${lib.optionalString herdrSessionRelay ''
        # The relay starts outside Safehouse and exposes only this agent's reports.
        # -I keeps host Python imports independent of the project and PYTHONPATH.
        launcher=(${pkgs.python3}/bin/python3 -I ${./herdr-session-relay.py} ${lib.escapeShellArg name} "''${launcher[@]}")
      ''}
      # The filter starts outside Safehouse too. In a devenv project that runs its
      # processes under process-compose, the agent gets status, logs, start, stop
      # and restart, and never the socket of process-compose itself.
      launcher=(${pkgs.python3}/bin/python3 -I ${./process-compose-filter.py} "''${launcher[@]}")

      exec "''${launcher[@]}" \
        --enable=agent-browser,clipboard,keychain,process-control,age-se \
        "''${safehouse_args[@]}" \
        -- \
        "''${command_env[@]}" \
        "${command}" \
        ${lib.escapeShellArgs commandArgs} \
        "''${agent_args[@]}"
    '';

  claude = mkAgentWrapper {
    name = "claude";
    command = "$HOME/.local/bin/claude";
    commandArgs = [ "--dangerously-skip-permissions" ];
    safehouseArgs = lib.optionals config.ddd.programs.claude-code.enable [
      "--append-profile=${config.xdg.configHome}/safehouse/claude.sb"
    ];
    herdrSessionRelay = true;
  };

  codex = mkAgentWrapper {
    name = "codex";
    command = "$HOME/.cache/.bun/bin/codex";
    commandArgs = [
      "--dangerously-bypass-approvals-and-sandbox"
      "--no-daemon"
    ];
    herdrSessionRelay = true;
  };

  omp = mkAgentWrapper {
    name = "omp";
    command = "${inputs.omp.packages.${pkgs.stdenv.hostPlatform.system}.omp}/bin/omp";
    safehouseArgs = [
      "--enable=microphone"
      "--append-profile=${config.xdg.configHome}/safehouse/omp.sb"
    ];
    herdrSessionRelay = true;
  };

  opencode = mkAgentWrapper {
    name = "opencode";
    command = "$HOME/.cache/.bun/bin/opencode";
    commandArgs = [ "--auto" ];
    commandEnv = [ "OPENCODE_ENABLE_EXA=1" ];
  };

in
{
  options.ddd.programs.safehouse.enable = lib.mkEnableOption "agent-safehouse";

  config = lib.mkIf cfg.enable {
    home.packages = [ safehouse safe claude codex opencode ];

    # Let the OMP module install the wrapper as its only omp executable.
    programs.omp.package = lib.mkIf config.ddd.programs.omp.enable omp;

    xdg.configFile."safehouse/nix.sb".source =
      config.lib.file.mkOutOfStoreSymlink
        "${config.home.configPath}/modules/home-manager/programs/safehouse/nix.sb";

    # Store copies, not out-of-store symlinks: an agent sandboxed in this repo
    # cannot widen these opt-in profiles for other sessions without a rebuild.
    xdg.configFile."safehouse/ssh-agent.sb".source = ./ssh-agent.sb;
    xdg.configFile."safehouse/terraform.sb".source = ./terraform.sb;
    xdg.configFile."safehouse/age-se.sb".source = ./age-se.sb;

    xdg.configFile."safehouse/git.sb".text = ''
      ;; $$exec-env-default=GIT_CONFIG_GLOBAL=${config.xdg.configHome}/git/safehouse$$
    '';

    xdg.configFile."git/safehouse".text = ''
      [include]
      	path = ${config.xdg.configHome}/git/config
      [url "https://github.com/"]
      	insteadOf = git@github.com:
      	insteadOf = ssh://git@github.com/
      [credential "https://github.com"]
      	helper =
      	helper = !${pkgs.gh}/bin/gh auth git-credential
    '';

    xdg.configFile."safehouse/claude.sb" = lib.mkIf config.ddd.programs.claude-code.enable {
      text = ''
        ;; ~/.claude/settings.json is an out-of-store symlink into this repo.
        (allow file-read* file-write*
            (subpath "${config.home.configPath}/modules/home-manager/programs/claude-code")
        )

        ;; Claude follows one symlink hop and stages its temp file in the
        ;; read-only home-manager-files store dir. Only EACCES triggers its
        ;; in-place fallback through the full symlink chain, so let the
        ;; filesystem deny that create instead of the sandbox (EPERM).
        ;; Sandbox regexes ignore {n} counts.
        (allow file-write-create
            (regex #"^/nix/store/[0-9a-z]+-home-manager-files/\.claude/settings\.json\.tmp\.[0-9]+\.[0-9a-f]+$")
        )
      '';
    };

    xdg.configFile."safehouse/omp.sb" = lib.mkIf config.ddd.programs.omp.enable {
      text = ''
        ;; OMP config, credentials, sessions, and runtime caches.
        (allow file-read* file-write*
            (home-subpath "/.omp")
            (subpath "${config.home.configPath}/modules/home-manager/programs/omp")
            (subpath "${config.xdg.dataHome}/omp")
            (subpath "${config.xdg.stateHome}/omp")
            (subpath "${config.xdg.cacheHome}/omp")
        )

        ;; Worker and broker IPC needs socket permissions, not just file access.
        ;; Keep access scoped to OMP runtime sockets and its temporary probes.
        (allow network-bind network-inbound
            (local unix-socket
                (path-regex (string-append "^" HOME_DIR "/\\.omp/run/.*\\.sock$")))
            (local unix-socket
                (path-regex #"^${lib.escapeRegex config.xdg.stateHome}/omp/run/.*\.sock$"))
            (local unix-socket
                (path-regex #"^(/private)?(/var/folders/[^/]+/[^/]+/T|/tmp)/omp-(daemon-smoke-[^/]+/run/broker|lsp-mux-smoke-[^/]+|ida-smoke-[^/]+|blob-smoke-[^/]+|text-predict-smoke-[^/]+/text-predict)\.sock$"))
        )
        (allow network-outbound
            (remote unix-socket
                (path-regex (string-append "^" HOME_DIR "/\\.omp/run/.*\\.sock$")))
            (remote unix-socket
                (path-regex #"^${lib.escapeRegex config.xdg.stateHome}/omp/run/.*\.sock$"))
            (remote unix-socket
                (path-regex #"^(/private)?(/var/folders/[^/]+/[^/]+/T|/tmp)/omp-(daemon-smoke-[^/]+/run/broker|lsp-mux-smoke-[^/]+|ida-smoke-[^/]+|blob-smoke-[^/]+|text-predict-smoke-[^/]+/text-predict)\.sock$"))
        )
      '';
    };
  };
}
