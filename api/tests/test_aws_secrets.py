import pytest

from api.aws_secrets import load_ssm_secrets


class FakeSSM:
    def __init__(self, params: dict[str, str]) -> None:
        self.params = params
        self.calls: list[dict] = []

    def get_parameters(self, Names: list[str], WithDecryption: bool) -> dict:
        self.calls.append({"Names": Names, "WithDecryption": WithDecryption})
        return {
            "Parameters": [{"Name": n, "Value": self.params[n]} for n in Names if n in self.params],
            "InvalidParameters": [n for n in Names if n not in self.params],
        }


def test_resolves_names_into_values() -> None:
    env = {
        "SSM_DATABASE_URL": "/sahaya/database-url",
        "SSM_GROQ_API_KEY": "",  # unused provider: skipped
        "OTHER": "x",
    }
    ssm = FakeSSM({"/sahaya/database-url": "postgresql://db"})
    assert load_ssm_secrets(env, ssm) == ["DATABASE_URL"]
    assert env["DATABASE_URL"] == "postgresql://db"
    assert ssm.calls == [{"Names": ["/sahaya/database-url"], "WithDecryption": True}]


def test_noop_without_ssm_variables() -> None:
    assert load_ssm_secrets({"PATH": "/bin"}, client=object()) == []


def test_missing_parameter_fails_startup() -> None:
    with pytest.raises(RuntimeError, match="missing SSM parameters"):
        load_ssm_secrets({"SSM_HF_TOKEN": "/sahaya/hf-token"}, FakeSSM({}))
