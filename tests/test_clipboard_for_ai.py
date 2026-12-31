# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What Mint takes from the clipboard for the AI or for a file: passwords and keys stay out of it, everything else comes through as it was.
No real clipboard (a stand-in), no network, nothing written outside the test's folder."""
import zipfile
from types import SimpleNamespace

import pytest

from mint.app import live
from mint.core import config, llm
from mint.knowledge import learner, teach
from mint.tools import clipboard as clip
from mint.tools import convert, macos

LONE = ["Xk9#mQ2$vL7p", "password: hunter2", "Summer2026?", "#BlueHorse2024!", "ghp_" + "aB3dE5fG7hI9jK1lM3nO5pQ7rS9tU1vW3xY5", "Password:\nhorse"]
SENTENCE = "To join: open Settings, choose Guest and type Xk9#mQ2$vL7p there, then press Join."


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """The stand-in clipboard (`copy`), what the AI was sent (`sent`), what it answers (`sheets`) and the spreadsheets made."""
    import AppKit
    now = SimpleNamespace(text="", kinds=["public.utf8-plain-text"], sent=[], sheets='{"sheets": [{"name": "A", "columns": ["Item"], "rows": [["Kettle"]]}]}')
    board = SimpleNamespace(types=lambda: now.kinds, stringForType_=lambda kind: now.text, readObjectsForClasses_options_=lambda *a: [], changeCount=lambda: 1)
    monkeypatch.setattr(clip, "_board", lambda: board)
    monkeypatch.setattr(AppKit, "NSPasteboard", SimpleNamespace(generalPasteboard=lambda: board))
    monkeypatch.setattr(config, "storage", lambda name: tmp_path)
    monkeypatch.setattr(live, "request", lambda: "")

    def see(content, *a, **k):
        now.sent.append("\n".join(str(c) for c in content))
        return now.sheets, "model"
    monkeypatch.setattr(llm, "see", see)

    def sheet(text):
        now.text = text
        before = set(tmp_path.glob("*.xlsx"))
        said = convert.data_to_sheet("clipboard", name=f"n{len(before)}", open_after=False)
        made = set(tmp_path.glob("*.xlsx")) - before
        assert len(made) <= 1
        return said, "".join(_inside(p) for p in made)
    now.sheet = sheet
    return now


def _inside(path):
    with zipfile.ZipFile(path) as book:
        return "\n".join(book.read(n).decode("utf-8", "ignore") for n in book.namelist() if n.endswith(".xml"))


# --- "put the clipboard into a spreadsheet" ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", LONE)
def test_a_lone_password_is_not_sent_to_the_ai_for_a_spreadsheet(mac, text):
    said, file = mac.sheet(text)
    assert mac.sent == [] and file == ""
    assert "looks like a password or key" in said and not any(part in said for part in text.split() if part.lower() != "password:")


def test_a_list_goes_to_the_ai_without_the_password_in_it(mac):
    said, _file = mac.sheet("Things to bring on Monday: the kettle and the cups. " + SENTENCE)
    assert len(mac.sent) == 1 and "Xk9" not in mac.sent[0] and "the kettle and the cups" in mac.sent[0]
    assert "left out" in said and "Xk9" not in said


@pytest.mark.parametrize("text", [
    "Site\tUser\tNote\nacme.example\talex\tXk9#mQ2$vL7p\nshop.example\tsam\thello",                             # by its look
    "Site\tUser\tPassword\nacme.example\talex\tsunshine22\nshop.example\tsam\tcorrect horse",                   # by its column
    "name,url,username,password\nAcme,https://acme.example,alex,sunshine22\nShop,https://shop.example,sam,horse",
    "Site,Login,Passwords (new)\nAcme,alex,sunshine22\nShop,sam,horse",
    "Site;userPassword;Town\nAcme;sunshine22;Rome\nShop;horse;Paris", "| Site | **Password** |\n|---|---|\n| Acme | `sunshine22` |\n| Shop | horse |",
    "Site\tAPI key\nAcme\tsunshine22\nShop\thorse", "Site\tUser\tpwd\nAcme\talex\tsunshine22\nShop\tsam\thorse",
    "User\talex\nPassword\tsunshine22\nTown\tRome", "Password\tsunshine22\nUser\talex", "Wi-Fi password:\tsunshine22\nTown:\tRome",
    "My logins\t\t\nSite\tUser\tPassword\nAcme\talex\tsunshine22\nShop\tsam\thorse\nBank\tkim\thorse",
    "Site,Note\nAcme,the password: sunshine22\nShop,call them", "site,user,password\nacme,alex,Blue,horse9\nshop,sam,horse\nb,kim,horse\nc,lee,horse\nd,jo,horse",
    "My logins\nSite,User,Password\nAcme,alex,sunshine22\nShop,sam,horse", "## Logins\n\n| Site | Password |\n|:---|---|\n| Acme | sunshine22 |",
    "Password\tsunshine22\nUser\talex\nTown\tRome", "Password\thorse\nUser\talex\nTown\tRome", "User\talex\nPassword\ta horse to the shop",
    "Site,Shared password\nAcme,sunshine22", "Site,Saved password\nAcme,horse", "Site,Enterprise password\nAcme,horse", "Site,Showroom password\nAcme,horse",
    "Site\tNote\nAcme\tXk9#mQ2$vLpwd", "Site\tNote\nAcme\tpassword=horsePassword",
    "Item,Price\nKettle,2\nCup,3\n\nSite,Password\nAcme,sunshine22\nShop,horse", "Site\tLogin\t\nName\tUser\tPassword\nAcme\talex\tsunshine22",
    "Password\tsunshine22", "Password\thorse", "Password\nsunshine22\nhorse",
    "Site\tPassword for VPN\nAcme\tsunshine22", "Site\tYour password\nAcme\thorse", "Site\tTemporary password (change on first login)\nAcme\tsunshine22",
    "site, user, password\nacme, alex, sunshine22\nshop, sam, correct horse",
    'folder,name,notes,login_password\n,Acme,"first line\nsecond line",sunshine22\n,Shop,,horse', "Item,Price\nKettle,2\nCup,3\n\nPortal,Employee,Password\nAcme,alex,sunshine22\nShop,sam,horse",
    "My card is 4111111111111111, use it\nThanks, Alex", "site, user, password\nacme, alex, sunshine22\nshop, sam, horse", "Password\t2FA\nsunshine22\tyes\nhorse\tno",
    "Acme,Xk9#mQ2$vL7p\nShop,hello,there\nBank", "Acme;ghp_" + "aB3dE5fG7hI9jK1lM3nO5pQ7rS9tU1vW3xY5\nShop;hello",
    "Updated\t12 March\nSite\tUsername\tPassword\tOwner\nAcme\talex\tsunshine22\tsam", "Team logins,March\nSite,Password,Owner\nAcme,sunshine22,sam\nShop,horse,kim",
    "Site,Password,2024\nAcme,sunshine22,yes", "Site\tPassword\rAcme\tsunshine22\rShop\thorse9x", "Site\tPassword\r\nAcme\tsunshine22\r\nShop\thorse9x",
    "Site, Password\nAcme, sunshine22\n\nShop, horse9x", "Site\tPassword\nAcme\tsunshine22\n\nShop\tmy horse rex 22", "Password\nsunshine\nhorse", "Password\nsunshine22\nblue horse\nhorse77", "Wi-Fi password\ncorrect horse battery",
    "Hi Sam, here are the logins\nEmployee,Password\nAlex,sunshine22\nSam,horse99", "Exported\t12 March\t\nEmployee\tTeam\tPassword\nAlex\tOps\tsunshine22\nSam\tHR\thorse99",
    'name,notes,login_username,login_password\nAcme,"recovery steps:\ncall the desk",alex,sunshine22\nShop,"a\nb",sam,horse77', 'Site;Note;Password\nAcme;"a\nb";sunshine22',
    "Item,Price,Qty\n" + "Cup,3,1\n" * 12 + "\nSite,Member,Password\nAcme,alex,sunshine22", "Name,Email,Role\nAlex,a@example.com,cook\n\nSite,Password,Expires\nAcme,sunshine22,May",
    "Site,User,Password\nAcme,alex,sunshine22\n\n\nShop,sam,horse77", "Service,Account,Password\napp,account,horsepassword\nShop,sam,horse",
    "Site, Password, Owner\nAcme, sunshine22, Ann\nShop, horse, Bob", "Site;Password;Balance\n" + "Acme;sunshine22;12,50\nShop;horse;3,20\n" * 4,
    "| Site | Password | Note |\n|---|---|---|\n" + "| Acme | sunshine22 | work,main |\n" * 8, "Site\tSign-in password\nAcme\tsunshine22", "Site\tLog in password\nAcme\thorse",
    "Site\tPassword / PIN\nAcme\thorse", '"Site", "Password"\n"Acme", "sunshine22"\n"Shop", "horse"', "Site\tPassword - Wifi\nAcme\thorse", "Site\tPassword [admin]\nAcme\thorse",
    "site, password, owner\nacme, sunshine22, bo\nshop, horse, al", "team, password\nacme, sunshine22\nshop, horse", "Wi-Fi\tHome\nPassword\tsunshine22", "Router\tAcme 3\nPassword\tsunshine22\nTown\tRome",
    "| Guest Wi-Fi | Home |\n|---|---|\n| Password | sunshine22 |", "Site\tPassword\nAcme\tshifthorse1\nShop\taltHORSE\nBank\tcmdhorse2024", "Item\tNote\nvpn\tuser al,Xk9#mQ2$vL7p\nb\tc",
    "Site\tWi-Fi Key\nAcme\thorse", "Site\tThe password\nAcme\thorse", "\ufeffPassword,Site\nhorse,Acme", "Site\tPwd.\nAcme\thorse", "Site\t\U0001f511 Password\nAcme\thorse",
    "Name\tCard\nAlex\t4111 1111 1111 1111\nSam\t378282246310005\nKim\t4111-1111-1111-1111 123", "Site\tUser\tPassword\nAcme\talex\tsunshine22\n\nsome other line\nand another one\nand one more"])
def test_passwords_in_a_copied_table_reach_neither_the_ai_nor_the_file(mac, text):
    said, file = mac.sheet(text)
    everything = said + file + "".join(mac.sent)
    assert not any(part in everything for part in ("Xk9", "sunshine22", "horse", "HORSE", "Blue", "ghp_", "4111", "3782"))
    assert "left out" in said or "did not use it" in said


def test_the_rest_of_the_table_is_there_and_the_person_is_told(mac):
    said, file = mac.sheet("Site\tUser\tPassword\nacme.example\talex\tsunshine22\nshop.example\tsam\tno")
    assert mac.sent == []
    assert all(word in file for word in ("Site", "User", "Password", "acme.example", "alex", "shop.example", "sam", "[hidden]"))
    assert "2 rows x 3 columns (Site, User, Password)" in said and "left out" in said


def test_a_password_in_the_first_row_is_not_said(mac):
    said, file = mac.sheet("alex\tXk9#mQ2$vL7p\nsam\thello")
    assert "Xk9" not in said + file and "alex" in file


ORDINARY = [
    [["Item", "Price", "Barcode"], ["Kettle", "24.50", "5012345678900"], ["Cup", "US$5million", "4006381333931"]],
    [["Order", "Day"], ["404-1234567-1234567", "2026-12-31"], ["404-7654321-7654321", "2026-12-30"]],
    [["Student", "Pass", "Fail"], ["Alex", "12", "3"], ["Sam", "9", "6"]],
    [["Token", "Price"], ["ETH", "3000"], ["SOL", "150"]], [["Key", "Status"], ["ACME-12", "Done"], ["ACME-13", "To do"]],
    [["Task", "Status"], ["Reset password", "Done"], ["Password policy", "Open"]],
    [["Field", "Type", "About"], ["username", "string", "the name"], ["password", "string", "at least 8 characters"]],
    [["User", "Has password", "Password changed"], ["alex", "yes", "2026-01-02"], ["sam", "no", "2026-02-03"]],
    [["File", "Link"], ["Q1&Q2-Results.xlsx", "https://example.com/watch?v=Ab12Cd34"], ["Notes2.md", "example.com?id=Ab12"]],
    [["Name", "Phone", "PIN code"], ["Alex", "+91 98765 43210", "560001"], ["Sam", "+44 20 7946 0958", "110001"]],
    [["Setting", "About"], ["CERT_PASSWORD", "The password you gave the file"], ["PORT", "8080"]],
    [["Library", "Used when", "Folder"], ["Claude", "there is an `ACME_API_KEY`", "extras/py3.12/claude"], ["Other", "always", "extras/other"]],
    [["App", "Price"], ["1Password", "2.99"], ["Kettle", "3"]], [["App", "Stars", "Price"], ["Apple Passwords", "0", "free"], ["Notes", "2", "free"]],
    [["Error", "Code", "Count"], ["Wrong password", "E102", "42"], ["Timeout", "E103", "7"]], [["Reason", "Count"], ["Invalid password", "311"], ["Password", "14"]],
    [["Setting", "Seconds"], ["Access token", "3600"], ["Max age password", "90"]],
    [["Channel", "Channel ID"], ["Acme", "UC_x5XG1OV2P6uZZ5FSM9Ttw"], ["Shop", "UC_y7XG1OV2P6uZZ5FSM9Ttq"]],
    [["Passwords", "12"], ["Cards", "3"]], [["Access token", "Refresh token"], ["1 hour", "30 days"]], [["Plan", "API keys"], ["Free", "1"], ["Pro", "Unlimited"]],
    [["Command", "Does"], ["passwd", "changes it"], ["ls", "lists files"]],
    [["Secret", "What it is"], ["CERT_PASSWORD", "The password you gave the file"]], [["Action", "Access key"], ["Save", "S"], ["Open", "O"]], [["Product", "License key", "Seats"], ["Acme", "see email", "5"]],
    [["Month", "API keys"], ["Jan", "1204"], ["Feb", "1388"]], [["Name", "API key"], ["Acme", "Active"], ["Shop", "Expired"]],
    [["Name", "Phone"], ["Li", "+86 138 0013 8000"], ["Jonas", "+49 1512 3456789"], ["Alex", "0044 20 7946 0958"]], [["Trip", "Days"], ["Rome", "2026-01-05 2026-01-09"]],
    [["Rule", "Password"], ["Length", "12 characters"]], [["Item", "Codes"], ["Kettle", "5012345678900 24"]],
    [["Order ID", "Total"], ["4053817265019384", "$10"]], [["Region", "Sales"], ["Rome", "1200 1350 1400 1500"]], [["Staff", "PW", "JD"], ["Monday", "early", "late"]],
    [["Do", "Access keys"], ["Save", "Alt+S"]], [["Topic", "Passwords", "Owner"], ["Training", "30 mins", "Sam"]],
    [["Name", "Ask"], ["USB-C-Hub-7in1-Grey-A8346", "OnePlus12?"], ["Kettle", "iPadAir5?"]], [["Compass words", "Way"], ["north", "up"]], [["Suite", "Result"], ["Lite", "Pass: 45 Fail: 2"]],
    [["Name", "Share"], ["A", "33.333333333333336"], ["B", "0.1428571428571428"]], [["Place", "Lat", "Lng"], ["Delhi", "28.613895466932366", "77.20900535583496"]],
    [["Order ID", "Customer"], ["ORD-2026000012345", "Sam"]], [["Passwords", "Sam"], ["Backups", "Kim"], ["Printer", "Alex"]], [["Things to check this week", "Owner"], ["Passwords", "Sam"], ["Backups", "Kim"]],
    [["Subject", "Result"], ["Maths", "Pass: distinction"], ["Music", "pass: 12 tests"]],
    [["Setting", "Now"], ["Password", "Sam"], ["Wi-Fi", "Home"]], [["Do", "Access key"], ["Save", "ctrl+shift+s"], ["Find", "cmd-f"]],
    [["Colon:", "Total:"], ["a", "1"], ["b", "2"]]]


@pytest.mark.parametrize("rows", ORDINARY)
@pytest.mark.parametrize("mark", ["\t", ","])
def test_ordinary_tables_come_through_unchanged(rows, mark):
    text = "\n".join(mark.join(row) for row in rows)
    split = convert._split_table(text)
    assert split == rows
    assert clip._clean_rows(split) == rows


@pytest.mark.parametrize("text", [
    "To sign in, open the app and type your password\nThen press Join and wait.", "1. Open Settings  2. Passwords\n3. Press the plus button",
    "If you lose it, use Settings to manage passwords\nand press Save.", "Open Passwords, then press Add.\nType the site name, then press Save.",
    "Under API keys, press Create.\nName it, then press Done.", "Wrong password, the page says.\nI tried twice, no luck.\nCan you help, please?",
    "Passwords, keys and cards\nBring them, please", "Your order 404-1234567-1234567 has shipped", "Order 404-1234567-1234567", "5012345678900", "Dune 978-0441013593",
    "5012345678900\n4006381333931\n9780441013593\n1767139200000", "Item\tBarcode\nKettle\t5012345678900",
    
    "Enter your password:\nThen press Join and wait for the host.\nThat is all.", "To reset your password: open Settings, then Account.\nThat is all.",
    "I learned the PRIVATE KEY stays on your machine. Run ssh-keygen now.",
    "self.box.setFrame_(AppKit.NSMakeRect(24, HERO_H - 46, w, 26))", "| Part | Does | Needs |\n|---|---|---|\n| Acme | talks | Your API key |\n| Shop | reads | nothing |",
    "Passwords\n1Password\nBitwarden\nKeePass", "One line\r\nand another, too\r\n",
    "Boarding pass: B12", "Your flight is at 9.\nBoarding pass: in Wallet, gate B12.", "Season pass: $45", "max_token: 4096\nmore: 2",
    "Username, password\nOpen the app, then sign in with both.",     "Call Li on +86 138 0013 8000 and Jonas on +49 1512 3456789 before Friday", "+86 138 0013 8000", "from 2026-01-05 to 2026-01-09, or 2026-02-05 2026-02-09",
    "2021 2022 2023 2024", "Revenue by year\n2021 2022 2023 2024\n1200 1350 1400 1500", "Compass: north", "Bypass: closed", "Adult pass: $45\nChild pass: $20",
    "Password\nForgot your password?\nSign in", "Phone 0091 9876 5432 1098", "Passwords\nAsk Sam for the list\nChange them in May", "Should we get the iPhone15? Tell me by Friday.", "Wishing you all a great year ahead #HappyNewYear2027!", "Acme-Laptop-Sales-Q4-2026",
    "Pass: 45  Fail: 2  Skipped: 1", "Maths pass = 40 marks, distinction = 75 marks", "28.613895466932366, 77.20900535583496", "pi is 3.141592653589793 roughly, as everyone knows", "Cash  -1234567890123", "IBAN DE68 2105 0170 0012 3456 78", " ".join(str(n) for n in range(1200, 2300, 50)),
    "Item,SKU,Qty,Price\nToaster,KT-689,32,317.36\nMixer,KT-100,2,24.50", "Date,Name,City,Amount\n2026-01-02,Alexander,Amsterdam,1045.20\n2026-01-03,Sam Lee,New York,12",
    "id,email,barcode\nA-102,alex@example.com,5012345678900\nA-103,sam.lee@example.com,4006381333931", '{"orderId":"A-10293","total":45.5,"currency":"USD"}',
    '[{"id":101,"name":"Acme","active":true},{"id":102,"name":"Shop","active":false}]', "Flight:AI-202,DEL-BOM,14:35,Gate:B12", "Chrome/141.0.7390.55,Safari/605.1.15",
    "Order:#AB-2026-00012;Status:Shipped", "Password: open Settings and click the button dated 2026-01-02 now", "Password\nEmail\nPhone number\nAddress",
    "Topics:\nlogin, signup, password\nsearch, filter, sort\ncart, checkout, payment", "Setup\tprinter, scanner, Wi-Fi password\nLunch\tpizza, salad, juice",
    "Recovery keys\niPhone 15\nMacBook Air M2\nYubiKey 5C", "Password\nReset flow\nOAuth2 login\nSSO", "INV-2026123100001", "Order no. INV-2026123100001 Sam paid", "Maths pass: 72\nEnglish pass: 65", "The one secret: season with salt early.", "Token: blue, seat 4",
    "Open Settings\nPasswords\nGeneral\nPrivacy", "Meeting transcript:\n" + "we talked at length " * 8000, 'He said:\n"' + "we talked at length\n" * 8000])
def test_ordinary_text_and_lists_are_not_touched(mac, text):
    assert clip.for_ai(text) == text
    mac.text = text
    assert macos.read_clipboard()[:4000] == text[:4000]


@pytest.mark.parametrize("text", ["pay with 4111 1111 1111 1111 123 by Monday at the latest", "my card is 4111-1111-1111-1111 and it runs until May",
                                  "4111111111111111", "4111111111111111 123", "4111 1111 1111 1111 5500 0000 0000 0004", "4111111111111111 12/27", "card-4111111111111111", "card-4111111111111111 for Sam to use", "ref -4111111111111111", "1 2 3 4111 1111 1111 1111 5 6 7 8 9 1200 1350 1400 1500 1600 1700 1800", "card 4111111111111111 123 exp 12/27",
                                  "8111411111111108", "the Amex is 378282246310005 for the hotel and the car"])
def test_a_card_number_is_left_out(text):
    assert not any(part in str(clip.for_ai(text)) for part in ("4111", "378282", "8111"))


@pytest.mark.parametrize("text, secret", [
    ("card on file 2027 4111 1111 1111 1111 thanks for booking", "4111 1111"), ("the vpn one is aB3$kd(9Lm2;Qx7Vt!pR4zW ok thanks a lot", "aB3$kd"),
    ("Settings\npassword = os.getenv('PW', 'sunshine22')\nand more of it", "sunshine22"), ("Settings\npassword: str = 'sunshine22'\nand more of it", "sunshine22"),
    ("Settings\npassword = None or 'sunshine22'\nand more of it", "sunshine22"), ("Here it is\nPassword:\n\nsunshine22\nsee you on Monday", "sunshine22"),
    ("Here it is\nPassword:\none two three four five six\nsee you on Monday", "four five"), ("Here it is\nPassword: open sesame street\nsee you on Monday", "sesame"),
    ("Here it is\nPassword: open the gate and say sesame\nsee you on Monday", "sesame"), ("the key sk-123456789012345 is for the office", "6789012"), ("Here it is\nclient secret: horsebattery nine\nsee you", "horsebattery"),
    ('{"user":"alex","password":"horse","town":"Rome"}', "horse"), ('{"id":101,"value":"ghp_' + 'aB3dE5fG7hI9jK1lM3nO5pQ7rS9tU1vW3xY5"}', "ghp_"),
    ("Item,Code,Qty\nKettle,aB3dE5fG7hI9jK1lM3nO5pQ7,2", "aB3dE5"), ("Name,Card\nAlexander,4111111111111111", "4111"), ("Here it is\npassword: Toaster,KT-689,32,317.36\nsee you", "KT-689"),
    ("Here it is\nwifi pass: horse\nsee you on Monday", "horse"), ("our office Wi-Fi is Summer2026! for all the guests", "Summer2026"), ("the licence is ABCD-1234-EFGH-5678-IJKL for the office", "EFGH"),
    ("Here it is\npassword: null island\nsee you on Monday", "island"), ("pay with 4111 1111 1111 1111 123 by Monday at the latest", "4111 1111"),
    ("Here it is\ntoken:\nsunshine22 (expires friday)\nsee you", "sunshine22")])
def test_what_mint_already_left_out_is_still_left_out(text, secret):
    assert secret not in clip._describe(SimpleNamespace(types=lambda: [], stringForType_=lambda kind: text, readObjectsForClasses_options_=lambda *a: []))
    assert secret not in str(clip.for_ai(text))


def test_a_table_ends_where_the_next_text_begins(mac):
    text = "Site,Password\nAcme,sunshine22\n\nHi Sam, see you at noon.\nBring the kettle, please."
    assert clip.for_ai(text) == text.replace("sunshine22", "[hidden]")
    _said, file = mac.sheet("Site\tPassword\nAcme\tsunshine22\n\nLunch\tat noon\nDemo\tat three")
    assert "at noon" in file and "at three" in file and "sunshine22" not in file


@pytest.mark.parametrize("names, row", [("Item\tPrice", "Kettle\t$450"), ("Name\tPhone", "Kim\t9876543210")])
def test_the_next_table_keeps_its_cells(mac, names, row):
    text = f"Site\tPassword\nAcme\thorse9X\n\n{names}\n{row}"
    assert clip.for_ai(text) == text.replace("horse9X", "[hidden]")
    rows = clip._clean_table(convert._split_table(text), text)
    assert rows[2:] == [names.split("\t"), row.split("\t")] and rows[1] == ["Acme", "[hidden]"]


def test_one_column_with_commas_makes_no_sheet_of_passwords(mac):
    said, file = mac.sheet("Password\nab,horse1\ncd,horse2\nef,horse3\ngh,horse4\nij,horse5")
    assert "did not use it" in said and not file and not mac.sent


def test_quotes_stay_where_a_cell_needs_them():
    text = 'name,user,password\n"Acme, Inc",alex,sunshine22'
    assert clip.for_ai(text) == text.replace("sunshine22", "[hidden]")


def test_a_long_list_takes_no_time():
    import time
    started = time.monotonic()
    clip.for_ai("name, user, password\n" * 20_000)
    clip.for_ai("a" + " " * 200_000 + "b,c")
    clip.for_ai("a for " * 33_000 + ",password")
    clip.for_ai("a" * 1_000_000)
    assert time.monotonic() - started < 6


def test_the_text_keeps_its_shape_around_what_is_left_out():
    text = "Logins, for Monday:\nSite,User,Password\nAcme,alex,sunshine22\nThen call Sam, please."
    assert clip.for_ai(text) == text.replace("sunshine22", "[hidden]")


def test_a_ticket_keeps_its_price(mac):
    said, file = mac.sheet("Ticket,Price\nDay pass: adults,45\nDay pass: children,20")
    assert "adults" in file and "children" in file and "left out" not in said


def test_an_ordinary_table_brings_no_notice(mac):
    said, file = mac.sheet("Item\tPrice\nKettle\t24.50\nCup\t3")
    assert "Kettle" in file and said.rstrip().endswith(".xlsx.") and "left out" not in said


def test_ordinary_text_goes_to_the_ai_as_it_was(mac):
    text = "Bring 2 kettles on Monday,\nand 14 cups; see https://example.com/list?v=Ab12Cd34 for the rest of it."
    said, _file = mac.sheet(text)
    assert text in mac.sent[0] and "left out" not in said


def test_an_empty_clipboard_and_a_hidden_one(mac):
    assert "empty" in mac.sheet("")[0]
    mac.kinds = ["public.utf8-plain-text", "org.nspasteboard.ConcealedType"]
    assert "does not read" in mac.sheet("Item\tPrice\nKettle\t2")[0] and mac.sent == []


# --- "learn this" -----------------------------------------------------------------------------------------------------------------

@pytest.fixture
def asked(monkeypatch):
    prompts = []
    monkeypatch.setattr(learner, "_ask", lambda prompt: prompts.append(prompt) or {"skip": "no how-to here"})
    return prompts


@pytest.mark.parametrize("text", LONE)
def test_a_lone_password_is_not_learned_from(mac, asked, text):
    mac.text = text
    said = learner.learn("clipboard")
    assert asked == [] and "looks like a password or key" in said


@pytest.mark.parametrize("text", [SENTENCE, "How to log in to the shop:\nPassword: sunshine22\nthen press Join.",
                                  "Site\tUser\tPassword\nAcme\talex\tsunshine22\nShop\tsam\tsunshine22",
                                  "How to join. " * 1535 + "then type " + "Xk9#mQ2$vL7p" * 4])
def test_learn_this_never_hands_a_password_on(mac, asked, text):
    mac.text = text
    said = learner.learn("clipboard")
    assert len(asked) == 1 and "Xk9" not in asked[0] and "sunshine22" not in asked[0]
    assert "left out" in said or len(text) > 19_000


def test_learn_this_from_ordinary_text_is_unchanged(mac, asked):
    mac.text = "To export: open File, choose Export To,\nthen PDF, and press Save."
    assert learner._gather("clipboard") == (mac.text, "the clipboard")
    assert "left out" not in learner.learn("clipboard")
    mac.text = "x " * 20_000
    assert len(learner._gather("clipboard")[0]) == 20_000


def test_learn_this_does_not_read_what_a_password_app_hid(mac, asked):
    mac.text, mac.kinds = "sunshine", ["public.utf8-plain-text", "org.nspasteboard.ConcealedType"]
    assert "does not read" in learner.learn("clipboard") and asked == []


# --- the other readers ------------------------------------------------------------------------------------------------------------

def test_the_old_read_clipboard_tool_keeps_the_same_rules(mac):
    for mac.text in LONE:
        assert "looks like a password or key" in macos.read_clipboard()
    mac.text = SENTENCE
    assert "Xk9" not in macos.read_clipboard() and "press Join." in macos.read_clipboard()
    mac.text = "hello there"
    assert macos.read_clipboard() == "hello there"
    mac.text = "a " * 4000
    assert macos.read_clipboard() == mac.text[:4000] + " … (truncated)"
    mac.kinds = ["org.nspasteboard.ConcealedType"]
    assert "does not read" in macos.read_clipboard()
    mac.text, mac.kinds = "", []
    assert macos.read_clipboard() == "The clipboard holds no text."


def test_a_lesson_keeps_no_copied_password(mac):
    mac.text = "Xk9#mQ2$vL7p"
    assert teach._clipboard_preview() == (None, 1)
    mac.text = SENTENCE
    assert teach._clipboard_preview() == (None, 1)
    mac.text = "hello there"
    assert teach._clipboard_preview() == ("hello there", 1)


def test_the_words_in_a_copied_picture_are_not_read_out_with_a_password(monkeypatch):
    monkeypatch.setattr(convert, "_clipboard", lambda prefer_image=False: ("image", None))
    monkeypatch.setattr(convert, "_recognise", lambda image: [])
    monkeypatch.setattr(convert, "_blocks", lambda found: [])
    monkeypatch.setattr(convert, "_copy", lambda text: None)
    monkeypatch.setattr(convert, "_as_text", lambda blocks, exact: SENTENCE)
    assert "Xk9" not in convert.ocr_copy("clipboard_image")
    monkeypatch.setattr(convert, "_as_text", lambda blocks, exact: "Open from nine to five")
    assert "Open from nine to five" in convert.ocr_copy("clipboard_image")
