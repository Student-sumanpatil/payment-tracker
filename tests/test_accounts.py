from concurrent.futures import ThreadPoolExecutor

from tests.conftest import auth_headers, new_account


def test_new_account_has_zero_balance_and_first_is_primary(client):
    headers = auth_headers(client)
    first = new_account(client, headers)
    second = new_account(client, headers, "Spare")
    assert first["balance_paise"] == first["available_paise"] == 0
    assert first["is_primary"] and not second["is_primary"]
    assert first["masked_number"].startswith("XXXX")


def test_wallet_and_bank_name_rules(client):
    headers = auth_headers(client)
    ok = client.post("/accounts", headers=headers,
                     json={"type": "WALLET", "nickname": "Pocket"})
    assert ok.status_code == 201 and ok.json()["masked_number"] is None
    for body in (
        {"type": "SAVINGS", "nickname": "x"},
        {"type": "WALLET", "nickname": "x", "bank_name": "Demo Bank"},
        {"type": "SYSTEM", "nickname": "x"},
    ):
        assert client.post("/accounts", headers=headers, json=body).status_code == 422


def test_switch_primary_and_rename(client):
    headers = auth_headers(client)
    first = new_account(client, headers)
    second = new_account(client, headers, "Spare")
    r = client.patch(f"/accounts/{second['id']}", headers=headers,
                     json={"is_primary": True, "nickname": "Salary"})
    assert r.status_code == 200 and r.json()["nickname"] == "Salary"
    flags = {a["id"]: a["is_primary"]
             for a in client.get("/accounts", headers=headers).json()}
    assert flags == {first["id"]: False, second["id"]: True}


def test_users_cannot_see_or_edit_each_others_accounts(client):
    asha = auth_headers(client)
    ravi = auth_headers(client, "ravi@example.com", "9000000002")
    account = new_account(client, asha)
    url = f"/accounts/{account['id']}"
    assert client.get(url, headers=ravi).status_code == 404
    assert client.patch(url, headers=ravi, json={"nickname": "mine"}).status_code == 404
    assert client.get("/accounts", headers=ravi).json() == []
    # the system funding account is nobody's
    assert client.get("/accounts/1", headers=asha).status_code == 404


def test_parallel_creation_respects_limit_and_single_primary(client, sql):
    headers = auth_headers(client)
    body = {"type": "WALLET", "nickname": "w"}
    with ThreadPoolExecutor(max_workers=10) as pool:
        codes = list(pool.map(
            lambda _: client.post("/accounts", headers=headers, json=body).status_code,
            range(10)))
    assert codes.count(201) == 5 and codes.count(409) == 5
    assert sql("SELECT count(*) FROM accounts WHERE is_primary")[0][0] == 1


def test_out_of_range_id_is_rejected_cleanly(client):
    headers = auth_headers(client)
    assert client.get(f"/accounts/{2**64}", headers=headers).status_code == 422
