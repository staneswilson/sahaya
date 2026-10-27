"""Load secrets from SSM Parameter Store at startup (AWS deployments only).

Lambda environment variables are visible to anyone who can read the function
configuration, so the template stores parameter *names* in SSM_<VAR>
variables and the real values are fetched here, decrypted, into the process
environment before settings are read. Locally nothing is set and this is a
no-op; .env works as usual.
"""

import os

PREFIX = "SSM_"


def load_ssm_secrets(environ: dict[str, str] | None = None, client=None) -> list[str]:
    """Resolve every non-empty SSM_<VAR>=<parameter name> into <VAR>=<value>.

    Returns the variable names that were set. Fails loudly if a parameter is
    missing: starting without a database URL or API key is worse than not starting.
    """
    env = os.environ if environ is None else environ
    wanted = {k.removeprefix(PREFIX): v for k, v in env.items() if k.startswith(PREFIX) and v}
    if not wanted:
        return []
    if client is None:
        import boto3

        client = boto3.client("ssm")

    response = client.get_parameters(Names=sorted(set(wanted.values())), WithDecryption=True)
    if response.get("InvalidParameters"):
        raise RuntimeError(f"missing SSM parameters: {response['InvalidParameters']}")
    values = {p["Name"]: p["Value"] for p in response["Parameters"]}
    for var, name in wanted.items():
        env[var] = values[name]
    return sorted(wanted)
