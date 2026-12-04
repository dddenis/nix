{ config, lib, pkgs, ... }:

let cfg = config.ddd.programs.ssh;

in
{
  options.ddd.programs.ssh.enable = lib.mkEnableOption "ssh";

  config = lib.mkIf cfg.enable {
    programs.ssh = {
      enable = true;
      enableDefaultConfig = false;

      settings."*" = {
        ForwardAgent = false;
        AddKeysToAgent = "yes";
        Compression = false;
        ServerAliveInterval = 0;
        ServerAliveCountMax = 3;
        HashKnownHosts = false;
        IdentityFile = "~/.ssh/id_ed25519";
        UserKnownHostsFile = "~/.ssh/known_hosts";
        ControlMaster = "no";
        ControlPath = "~/.ssh/master-%r@%n:%p";
        ControlPersist = "no";
        KexAlgorithms = "^mlkem768x25519-sha256,sntrup761x25519-sha512";
      };

      extraConfig = lib.mkIf pkgs.stdenv.hostPlatform.isDarwin ''
        UseKeychain yes
      '';
    };
  };
}
