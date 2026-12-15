import argparse
import getpass
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

STORE = Path.home() / ".aws" / "open"
MFA_SESSION_SECONDS = 900
ROLE_SECONDS = 3600
NEXT_CODE_SECONDS = 35


def fail(message):
    sys.exit(f"aws-open: {message}")


def short_name(profile):
    return profile.partition("-")[2] or profile


def print_credentials(profile):
    try:
        credentials = json.loads((STORE / f"{profile}.json").read_text())
        expires = datetime.fromisoformat(credentials["Expiration"])
    except (OSError, ValueError, KeyError):
        expires = None
    if expires is None or expires <= datetime.now(timezone.utc):
        fail(
            f"{profile} is not open. Ask the user to run this in their own terminal: "
            f"aws-open {short_name(profile)}"
        )
    print(json.dumps(credentials))


def save_credentials(profile, credentials):
    STORE.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=STORE)
    try:
        with os.fdopen(fd, "w") as file:
            json.dump(
                {
                    "Version": 1,
                    "AccessKeyId": credentials["AccessKeyId"],
                    "SecretAccessKey": credentials["SecretAccessKey"],
                    "SessionToken": credentials["SessionToken"],
                    "Expiration": credentials["Expiration"].isoformat(),
                },
                file,
            )
        os.replace(temporary, STORE / f"{profile}.json")
    except BaseException:
        os.unlink(temporary)
        raise


def select_profiles(names, profiles):
    openable = [name for name, values in profiles.items() if "open_role_arn" in values]
    selected = []
    for name in names:
        matches = [p for p in openable if p == name] or [p for p in openable if short_name(p) == name]
        if len(matches) != 1:
            known = ", ".join(sorted(short_name(p) for p in openable)) or "none"
            fail(f"{name!r} does not name one profile with open_role_arn. Known: {known}")
        if matches[0] not in selected:
            selected.append(matches[0])
    return selected


def one_password_code(reference):
    result = subprocess.run(["op", "read", f"{reference}?attribute=otp"], stdout=subprocess.PIPE, text=True)
    code = result.stdout.strip()
    return code if result.returncode == 0 and re.fullmatch(r"[0-9]{6}", code) else None


def typed_code(serial):
    if not sys.stdin.isatty():
        fail("1Password gave no MFA code, and there is no terminal to type one in")
    code = getpass.getpass(f"Enter MFA code for {serial}: ").strip()
    if not re.fullmatch(r"[0-9]{6}", code):
        fail("the MFA code must be six digits")
    return code


def next_code(reference, used):
    deadline = time.monotonic() + NEXT_CODE_SECONDS
    while time.monotonic() < deadline:
        code = one_password_code(reference)
        if code and code != used:
            return code
        time.sleep(1)
    fail("1Password showed no new MFA code")


def open_mfa_session(boto3, errors, source, settings):
    serial = settings.get("mfa_serial")
    if not serial:
        fail(f"mfa_serial is not set for profile {source}")
    reference = settings.get("open_mfa_code")

    sts = boto3.Session(profile_name=source).client("sts")

    def request(code):
        return sts.get_session_token(
            SerialNumber=serial, TokenCode=code, DurationSeconds=MFA_SESSION_SECONDS
        )["Credentials"]

    code = one_password_code(reference) if reference else None
    try:
        if code is None:
            return request(typed_code(serial))
        try:
            return request(code)
        except errors.ClientError as error:
            if "MultiFactorAuthentication failed" not in str(error):
                raise
            print("The MFA code was already used. Waiting for the next one.", file=sys.stderr)
            return request(next_code(reference, code))
    except (errors.ClientError, errors.BotoCoreError) as error:
        fail(f"MFA login failed: {error}")


def open_profiles(names):
    import boto3
    import botocore.exceptions as errors
    import botocore.session

    for variable in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE"):
        os.environ.pop(variable, None)

    profiles = botocore.session.Session().full_config["profiles"]
    selected = select_profiles(names, profiles)

    sources = {}
    failed = False
    roles = {profile: profiles[profile]["open_role_arn"].rpartition("/")[2] for profile in selected}
    width = max(len(short_name(profile)) for profile in selected)
    role_width = max(len(role) for role in roles.values())
    for profile in selected:
        settings = profiles[profile]
        source = settings.get("open_source_profile")
        if source not in profiles:
            fail(f"open_source_profile of {profile} is not a profile")
        if source not in sources:
            session = open_mfa_session(boto3, errors, source, profiles[source])
            sources[source] = boto3.client(
                "sts",
                region_name=profiles[source].get("region"),
                aws_access_key_id=session["AccessKeyId"],
                aws_secret_access_key=session["SecretAccessKey"],
                aws_session_token=session["SessionToken"],
            )
        label = short_name(profile).ljust(width)
        try:
            credentials = sources[source].assume_role(
                RoleArn=settings["open_role_arn"],
                RoleSessionName=f"aws-open-{int(time.time())}",
                DurationSeconds=ROLE_SECONDS,
            )["Credentials"]
        except (errors.ClientError, errors.BotoCoreError) as error:
            print(f"{label}  failed: {error}", file=sys.stderr)
            failed = True
            continue
        save_credentials(profile, credentials)
        until = credentials["Expiration"].astimezone().strftime("%H:%M")
        print(f"{label}  {roles[profile].ljust(role_width)}  until {until}")
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(
        prog="aws-open", description="Open AWS role profiles for one hour with one MFA code."
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("profiles", nargs="*", default=[], metavar="profile")
    group.add_argument("--print", dest="print_profile", metavar="PROFILE", help="for credential_process")
    arguments = parser.parse_args()
    if arguments.print_profile:
        return print_credentials(arguments.print_profile)
    return open_profiles(arguments.profiles)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
