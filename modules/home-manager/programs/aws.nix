{ config, lib, pkgs, ... }:

let
  cfg = config.ddd.programs.aws;

  # The template on stdin holds only references; the key leaves op through a pipe,
  # never argv, env or a file.
  aws-op-creds = pkgs.writeShellScriptBin "aws-op-creds" ''
    set -eu
    if [ "$#" -ne 1 ]; then
      echo "usage: aws-op-creds op://<vault>/<item>" >&2
      exit 2
    fi
    printf '{"Version":1,"AccessKeyId":"{{ %s/access-key-id }}","SecretAccessKey":"{{ %s/secret-access-key }}"}\n' "$1" "$1" |
      ${pkgs._1password-cli}/bin/op inject
  '';

in
{
  options.ddd.programs.aws.enable = lib.mkEnableOption "aws";

  # ~/.aws/config itself is not managed here: the profiles are kept outside this repo.
  config = lib.mkIf cfg.enable {
    home.packages = [
      pkgs.unstable.awscli2
      aws-op-creds
    ];
  };
}
