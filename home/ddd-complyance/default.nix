{ config, options, pkgs, ... }:

let
  ageIdentity = "${config.xdg.configHome}/sops/age/secure_enclave.txt";

in
{
  profiles.gui.enable = true;

  home.username = "ddd";

  home.packages = with pkgs; [
    _1password-cli
    age
    age-plugin-se
    sops

    unstable.datadog-pup
    unstable.temporal-cli
  ];

  ddd.hosts = {
    abra.enable = true;
  };

  ddd.programs.aws.enable = true;

  ddd.programs.rclone = {
    enable = true;
    inherit ageIdentity;
    agePlugins = [ pkgs.age-plugin-se ];
  };

  programs.git.includes = [
    {
      condition = "hasconfig:remote.*.url:git@github.com:complyance/**";
      contents = {
        user.email = "denis.goncharenko@complyance.com";
      };
    }
  ];

  sops.age.keyFile = ageIdentity;
  sops.age.plugins = [ pkgs.age-plugin-se ];
  # One Touch ID prompt for each run instead of one for each secret.
  sops.package = options.sops.package.default.overrideAttrs (old: {
    patches = (old.patches or [ ]) ++ [ ./sops-install-secrets-decrypt-once.patch ];
  });
  sops.defaultSopsFile = ./secrets.yaml;

  # For the sops CLI: it looks only for a keys.txt by default.
  home.sessionVariables.SOPS_AGE_KEY_FILE = ageIdentity;
}
