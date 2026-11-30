from pathlib import Path


def test_render_blueprint_does_not_deploy_or_create_a_second_identity_provider():
    blueprint = Path("render.yaml").read_text(encoding="utf-8")
    assert "iris-idp-sso" not in blueprint
    assert "auth_app:app" not in blueprint
    assert "databases:" not in blueprint
    assert "name: iris-web-svm" in blueprint
    assert "sync: false" in blueprint


def test_environment_example_uses_existing_shared_auth_and_separate_db():
    example = Path(".env.example").read_text(encoding="utf-8")
    assert "shared-auth-1cvp.onrender.com" in example
    assert "DATABASE_URL=sqlite:///./iris.db" in example
    assert "OAUTH_CLIENT_ID=iris-app" in example
    assert "ADMIN_PASSWORD=" not in example
    assert "OAUTH_CLIENTS_JSON=" not in example
