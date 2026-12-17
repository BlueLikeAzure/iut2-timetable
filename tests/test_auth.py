import pytest

from auth import (AccessCodes, LoginLimiter, add_code, load_access, new_code, new_session, normalize_code,
                  revoke_code, session_code)

NOW = 1_800_000_000  # un instant fixe, en secondes Unix


def test_code_format():
    code = new_code()
    assert len(code) == 14 and code.count("-") == 2
    assert not set(normalize_code(code)) & set("01ILO")  # pas de caractères ambigus
    assert new_code() != new_code()


def test_codes_are_stored_hashed(tmp_path):
    path = tmp_path / "access.json"
    code = add_code(path, "Léa")
    assert normalize_code(code) not in path.read_text(encoding="utf-8")
    [entry] = load_access(path)
    assert entry["name"] == "Léa" and entry["revoked_at"] is None


def test_code_is_checked_loosely(tmp_path):
    path = tmp_path / "access.json"
    code = add_code(path, "Léa")
    codes = AccessCodes(path)
    code_id = load_access(path)[0]["id"]
    # minuscules, espaces, tirets oubliés : le même code
    for typed in (code, code.lower(), code.replace("-", ""), f"  {code.replace('-', ' ')} "):
        assert codes.check(typed) == code_id
    assert codes.check("AAAA-BBBB-CCCC") is None
    assert codes.check("") is None


def test_no_access_file_means_no_access(tmp_path):
    codes = AccessCodes(tmp_path / "absent.json")
    assert codes.check("AAAA-BBBB-CCCC") is None
    assert not codes.is_active("abc")


def test_revocation_is_seen_without_restart(tmp_path):
    path = tmp_path / "access.json"
    code = add_code(path, "Léa")
    codes = AccessCodes(path)
    code_id = codes.check(code)
    assert codes.is_active(code_id)

    revoke_code(path, "Léa")
    assert not codes.is_active(code_id)
    assert codes.check(code) is None


def test_one_active_code_per_name(tmp_path):
    path = tmp_path / "access.json"
    add_code(path, "Léa")
    with pytest.raises(ValueError):
        add_code(path, "Léa")
    revoke_code(path, "Léa")
    add_code(path, "Léa")  # un nouveau code après révocation
    with pytest.raises(ValueError):
        revoke_code(path, "Personne")


def test_session_cookie():
    cookie = new_session("secret", "c0de1d", days=180, now=NOW)
    assert session_code("secret", cookie, now=NOW + 179 * 86400) == "c0de1d"
    assert session_code("secret", cookie, now=NOW + 181 * 86400) is None  # expiré
    assert session_code("autre secret", cookie, now=NOW) is None           # secret changé


def test_tampered_cookie_is_rejected():
    cookie = new_session("secret", "c0de1d", days=1, now=NOW)
    code_id, expires, signature = cookie.split(".")
    assert session_code("secret", f"{code_id}.{int(expires) + 10**8}.{signature}", now=NOW) is None
    assert session_code("secret", f"autre1.{expires}.{signature}", now=NOW) is None  # autre code
    assert session_code("secret", "", now=NOW) is None
    assert session_code("secret", "abc.def", now=NOW) is None
    # ancien format de cookie (avant les codes d'accès) : refusé, pas d'erreur
    assert session_code("secret", f"{expires}.{signature}", now=NOW) is None


def test_limiter_per_ip():
    limiter = LoginLimiter(per_ip=5, total=20, window_seconds=900)
    for _ in range(5):
        assert not limiter.blocked("1.2.3.4", NOW)
        limiter.record_failure("1.2.3.4", NOW)
    assert limiter.blocked("1.2.3.4", NOW)
    assert not limiter.blocked("5.6.7.8", NOW)
    assert not limiter.blocked("1.2.3.4", NOW + 901)  # la fenêtre de 15 min est passée


def test_limiter_total():
    limiter = LoginLimiter(per_ip=5, total=20, window_seconds=900)
    for i in range(20):
        limiter.record_failure(f"10.0.0.{i}", NOW)
    assert limiter.blocked("192.168.1.1", NOW)
