{ config, inputs, lib, ... }:

{
  imports = [
    inputs.sops-nix.homeManagerModule
  ];

  sops.age.keyFile = lib.mkDefault "${config.xdg.configHome}/sops/age/keys.txt";
}
