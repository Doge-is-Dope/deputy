import asyncio
import base64
import json
import os
from dataclasses import replace

import pytest

from computer_use.adapters import build_stores
from computer_use.config import Settings
from computer_use.storage.desktops import ADJECTIVES, ANIMALS, DesktopSpec, SealError, Sealer, Secrets, fun_name, save_numbered
from computer_use.storage.mongo import MongoDesktopStore
from computer_use.users import user_id

KEY = base64.urlsafe_b64encode(os.urandom(32)).decode()
PC = DesktopSpec("office-pc", "Office PC", "rdp", "pc.example.test", username="sample-user")
LOCAL = DesktopSpec("linux-1", "Linux", "local", os="linux")
TOOLS = "https://sample-token@pc.example.test:8443/" + "ab" * 32
OTHER_TOOLS = "https://other-token@[fd00::7]/" + "cd" * 32


@pytest.fixture
async def desktops(store_settings):
    stores = build_stores(replace_key(store_settings, KEY))
    yield stores.desktops
    await stores.runs.close()


def replace_key(settings: Settings, key: str | None) -> Settings:
    return settings.model_copy(update={"secret_key": key and Settings(_env_file=None, secret_key=key).secret_key})


async def test_a_saved_desktop_lists_without_its_secrets_which_open_only_for_connecting(desktops):
    saved = await desktops.save("local", PC, Secrets(password="sample-pass", tools_url=TOOLS))

    assert (saved.has_password, saved.has_tools, saved.os) == (True, True, "windows")
    assert saved.tools_address == "pc.example.test:8443"  # shown with only its token hidden
    assert await desktops.list("local") == [saved]
    assert "sample-pass" not in repr(saved) and "sample-token" not in repr(saved)
    # Only a saved URL sets the address shown for it.
    assert (await desktops.save("local", replace(PC, tools_address="elsewhere.test:1"))).tools_address == \
        "pc.example.test:8443"
    assert await desktops.secrets("local", "office-pc") == Secrets("sample-pass", TOOLS)
    assert await desktops.list("other") == [] and await desktops.secrets("other", "office-pc") == Secrets("", "")


async def test_saving_without_secrets_keeps_them_and_an_empty_one_removes_it(desktops):
    await desktops.save("local", PC, Secrets(password="sample-pass", tools_url=TOOLS))
    renamed = await desktops.save("local", replace(PC, name="Front desk"))
    assert (renamed.name, renamed.has_password, renamed.tools_address) == ("Front desk", True, "pc.example.test:8443")
    replaced = await desktops.save("local", PC, Secrets(tools_url=OTHER_TOOLS))
    assert replaced.tools_address == "[fd00::7]:8767"
    cleared = await desktops.save("local", PC, Secrets(tools_url=""))
    assert (cleared.has_password, cleared.has_tools, cleared.tools_address) == (True, False, "")


@pytest.mark.parametrize("change", [
    {"address": "other.example.test"}, {"username": "admin"}, {"domain": "corp"},
])
async def test_pointing_a_desktop_elsewhere_drops_its_secrets(desktops, change):
    await desktops.save("local", PC, Secrets(password="sample-pass", tools_url=TOOLS))
    moved = await desktops.save("local", replace(PC, **change))
    assert (moved.has_password, moved.has_tools, moved.tools_address) == (False, False, "")
    assert await desktops.secrets("local", "office-pc") == Secrets("", "")


async def test_a_deleted_desktop_is_gone(desktops):
    await desktops.save("local", PC)
    assert await desktops.delete("local", "office-pc") is True
    assert await desktops.list("local") == [] and await desktops.delete("local", "office-pc") is False


@pytest.mark.parametrize("bad, message", [
    ({"id": "Office PC"}, "id"), ({"name": "  "}, "name"), ({"kind": "x11"}, "kind"), ({"address": ""}, "address"),
    ({"username": "sample-user\n/admin"}, "one line"), ({"os": "macos"}, "remote one Windows"),
    ({"os": "linux"}, "remote one Windows"),
])
async def test_a_malformed_desktop_is_refused(desktops, bad, message):
    with pytest.raises(ValueError, match=message):
        await desktops.save("local", replace(PC, **bad))


async def test_a_local_computer_has_no_address_and_no_secrets(desktops):
    assert await desktops.save("local", LOCAL) == LOCAL
    for bad in ({"address": "pc.example.test"}, {"username": "desktop"}):
        with pytest.raises(ValueError, match="a local computer takes no address, user or domain"):
            await desktops.save("local", replace(LOCAL, **bad))
    with pytest.raises(ValueError, match="a local computer runs Linux"):
        await desktops.save("local", replace(LOCAL, os="windows"))
    with pytest.raises(ValueError, match="no password"):
        await desktops.save("local", LOCAL, Secrets(password="sample-pass"))
    with pytest.raises(ValueError, match="only a Windows computer takes a Windows Tools URL"):
        await desktops.save("local", LOCAL, Secrets(tools_url=TOOLS))


async def test_a_computer_keeps_whether_it_is_local_since_a_local_ones_files_go_with_it(desktops):
    await desktops.save("local", PC)
    await desktops.save("local", LOCAL)
    with pytest.raises(ValueError, match="stays local"):
        await desktops.save("local", replace(LOCAL, kind="rdp", address="pc.example.test", os="windows"))
    with pytest.raises(ValueError, match="stays local"):
        await desktops.save("local", DesktopSpec(PC.id, PC.name, "local", os="linux"))


async def test_a_windows_tools_url_of_another_shape_is_refused_without_repeating_it(desktops):
    with pytest.raises(ValueError, match="must be https://") as refused:
        await desktops.save("local", PC, Secrets(tools_url="https://sample-token@host"))
    assert "sample-token" not in str(refused.value)


def test_a_fun_name_is_one_the_user_has_not_used_while_any_is_left():
    names = {f"{adjective} {animal}" for adjective in ADJECTIVES for animal in ANIMALS}
    assert len(names) == 144 and all(name.isascii() for name in names)
    left = sorted(names)[7]
    assert {fun_name(names - {left}) for _ in range(20)} == {left}
    assert fun_name(names) in names  # all used: save_numbered numbers it


async def test_a_name_is_numbered_past_the_users_other_computers(desktops):
    names = [(await save_numbered(desktops, "local", replace(LOCAL, id=f"linux-{n}"))).name for n in range(3)]
    assert names == ["Linux", "Linux 2", "Linux 3"]
    assert (await save_numbered(desktops, "local", replace(LOCAL, id="linux-1", name="Linux 2"))).name == "Linux 2"
    long = "桌" * 80
    await desktops.save("local", replace(LOCAL, id="long", name=long))
    assert (await save_numbered(desktops, "local", replace(LOCAL, id="longer", name=long + "甲"))).name == "桌" * 78 + " 2"
    assert (await save_numbered(desktops, "other", LOCAL)).name == "Linux"  # each user's names are their own


def legacy(tmp_path, *rows: dict):
    """A files store holding rows saved by an earlier version."""
    settings = Settings(_env_file=None, data_dir=tmp_path, secret_key=KEY)
    path = tmp_path / "users" / "local" / "desktops.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(list(rows)))
    return build_stores(settings).desktops


async def test_a_windows_computer_saved_before_computers_had_an_os_keeps_its_password(tmp_path):
    store = legacy(tmp_path)
    await store.save("local", PC, Secrets(password="sample-pass"))
    path = tmp_path / "users" / "local" / "desktops.json"
    rows = json.loads(path.read_text())
    for row in rows:
        del row["os"], row["tools_address"]
    path.write_text(json.dumps(rows))
    assert (await store.get("local", PC.id)).os == "windows"
    renamed = await store.save("local", replace(PC, name="Front desk"))
    assert renamed.has_password and (await store.secrets("local", PC.id)).password == "sample-pass"


async def test_a_display_saved_by_an_earlier_version_is_dropped_and_frees_its_name(tmp_path):
    store = legacy(tmp_path, {"id": "lab", "name": "Display", "kind": "x11", "address": ":7", "username": "",
                              "domain": ""})
    assert await store.list("local") == [] and await store.get("local", "lab") is None
    assert (await store.save("local", replace(PC, name="Display"))).name == "Display"
    assert (await save_numbered(store, "local", DesktopSpec("pc-2", "Display", "rdp", "pc.example.test"))).name \
        == "Display 2"
    path = tmp_path / "users" / "local" / "desktops.json"
    assert [row["kind"] for row in json.loads(path.read_text())] == ["rdp", "rdp"]


async def test_without_a_key_a_desktop_saves_but_a_secret_does_not(tmp_path):
    store = build_stores(Settings(_env_file=None, data_dir=tmp_path)).desktops
    assert (await store.save("local", PC)).has_password is False
    with pytest.raises(ValueError, match="CU_SECRET_KEY") as refused:
        await store.save("local", PC, Secrets(password="sample-pass"))
    assert refused.value.reason == "no_secret_key"


async def test_secrets_never_reach_the_file_in_the_clear_and_do_not_open_with_another_key(tmp_path):
    settings = Settings(_env_file=None, data_dir=tmp_path, secret_key=KEY)
    await build_stores(settings).desktops.save("local", PC, Secrets(password="sample-pass"))
    assert "sample-pass" not in (tmp_path / "users" / "local" / "desktops.json").read_text()
    other = build_stores(settings.model_copy(update={"secret_key": Settings(
        _env_file=None, secret_key=base64.urlsafe_b64encode(os.urandom(32)).decode()).secret_key})).desktops
    with pytest.raises(SealError):
        await other.secrets("local", "office-pc")


async def test_a_sealed_secret_moved_to_another_desktop_or_user_does_not_open(tmp_path):
    settings = Settings(_env_file=None, data_dir=tmp_path, secret_key=KEY)
    store = build_stores(settings).desktops
    await store.save("local", PC, Secrets(password="sample-pass"))
    await store.save("local", replace(PC, id="front-desk", name="Front desk"))
    path = tmp_path / "users" / "local" / "desktops.json"
    stored = json.loads(path.read_text())
    stored[1]["password"] = stored[0]["password"]
    path.write_text(json.dumps(stored))
    with pytest.raises(SealError):
        await store.secrets("local", "front-desk")


def test_a_key_must_be_32_bytes():
    with pytest.raises(ValueError, match="32 bytes"):
        Sealer("short")


async def test_independent_writers_cannot_save_two_desktops_under_the_same_visible_name(store_settings):
    left, right = build_stores(store_settings), build_stores(store_settings)
    label = "桌" * 80
    try:
        results = await asyncio.gather(
            left.desktops.save("alice", replace(PC, id="one", name=label + " A")),
            right.desktops.save("alice", replace(PC, id="two", name=label + " B")),
            return_exceptions=True,
        )
        saved, = [result for result in results if isinstance(result, DesktopSpec)]
        refused, = [result for result in results if isinstance(result, ValueError)]
        assert str(refused) == f"a computer named {label} is saved already"
        assert await left.desktops.list("alice") == [saved]
        assert (await right.desktops.save("bob", replace(PC, name=label))).name == label
        assert (await right.desktops.save("alice", saved)).id == saved.id
        other = await left.desktops.save("alice", replace(PC, id="other", name="Other"))
        with pytest.raises(ValueError, match="is saved already"):
            await right.desktops.save("alice", replace(other, name=label))
        assert await left.desktops.get("alice", "other") == other
        assert await left.desktops.delete("alice", saved.id)
        assert (await right.desktops.save("alice", replace(other, name=label))).name == label
    finally:
        await asyncio.gather(left.runs.close(), right.runs.close())


async def test_concurrent_edits_to_one_desktop_keep_fields_that_each_writer_omitted(desktops, monkeypatch):
    await desktops.save("local", PC)
    if isinstance(desktops, MongoDesktopStore):
        # Both requests have read the initial record before either writes.
        reads = 0
        both_read = asyncio.Event()
        original = desktops.desktops.find_one

        async def synchronized_read(*args, **kwargs):
            nonlocal reads
            result = await original(*args, **kwargs)
            reads += 1
            if reads == 2:
                both_read.set()
            await asyncio.wait_for(both_read.wait(), 3)
            return result

        monkeypatch.setattr(desktops.desktops, "find_one", synchronized_read)
    await asyncio.gather(
        desktops.save("local", PC, Secrets(password="sample-pass")),
        desktops.save("local", PC, Secrets(tools_url=TOOLS)),
    )
    assert await desktops.secrets("local", PC.id) == Secrets("sample-pass", TOOLS)


async def test_a_database_drops_displays_saved_by_an_earlier_version_as_it_opens(store_settings):
    settings = replace_key(store_settings, KEY)
    stores = build_stores(settings)
    if not isinstance(stores.desktops, MongoDesktopStore):
        await stores.runs.close()
        pytest.skip("the files store drops them as it reads (above)")
    await stores.desktops.desktops.insert_one({"user": user_id("local"), "id": "lab", "name": "Display", "kind": "x11",
                                               "address": ":7", "saved": 1.0})
    await stores.runs.close()
    reopened = build_stores(settings)
    try:
        assert await reopened.desktops.desktops.count_documents({"kind": "x11"}) == 0
        assert (await reopened.desktops.save("local", replace(PC, name="Display"))).name == "Display"
    finally:
        await reopened.runs.close()
