# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Buttons that delete, send or buy, in other languages than English.

The operator's list of risky words (operator.RISKY_WORDS) is English, so on a German Mac "Endgültig löschen" was
pressed without asking. This is for short labels of buttons and menu commands only, not for running text. A word that
mostly means something else on a button is left out: Spanish "ordenar" and Italian "ordina" sort a list, Dutch "boeken"
are books, German "Zahlen" are numbers.
"""

from __future__ import annotations

import re
import unicodedata

WORDS_MOST = 6                 # a longer label is a sentence, a title or somebody's text
SIGNS_MOST = 14                # the same for scripts without spaces

# English word -> the buttons, by language: de, es, fr, it, pt, nl, pl, sv, da/no, tr, ru, uk, hi, ar.
_SPACED = {
    "delete": """löschen; endgültig löschen; entfernen; eliminar; borrar; supprimer; effacer; elimina; eliminare; cancella;
        rimuovi; excluir; apagar; verwijderen; verwijder; usuń; radera; ta bort; slet; slett; fjern; sil; kaldır;
        удалить; стереть; видалити; стерти; हटाएं; हटाएँ; मिटाएं; मिटाएँ; डिलीट करें; حذف; مسح""",
    "empty": """papierkorb leeren; papierkorb entleeren; vaciar papelera; vaciar la papelera; vider la corbeille; vuota il cestino;
        vuota cestino; svuota cestino; svuota il cestino; esvaziar lixo; esvaziar lixeira; esvaziar o lixo; prullenmand legen;
        leeg prullenmand; opróżnij kosz; töm papperskorgen; tøm papirkurv; tøm papirkurven; tøm papirkorgen; çöp sepetini boşalt;
        çöpü boşalt; очистить корзину; очистить корзину…; очистити смітник; ट्रैश खाली करें; إفراغ سلة المهملات""",
    "send": """senden; absenden; abschicken; verschicken; enviar; envoyer; invia; inviare; verzenden; versturen; verstuur; wyślij;
        skicka; gönder; отправить; надіслати; відправити; भेजें; إرسال; ارسال""",
    "submit": "einreichen; soumettre; inoltra; submeter; indienen; prześlij; skicka in; indsend; send inn; подать; подати; जमा करें; تقديم",
    "buy": """kaufen; jetzt kaufen; comprar; comprar ahora; comprar agora; acheter; acheter maintenant; acquista; acquista ora;
        compra ora; compra; kopen; nu kopen; kup; kup teraz; köp; köp nu; køb; køb nu; kjøp; kjøp nå; satın al; hemen al; купить;
        купить сейчас; купити; придбати; खरीदें; अभी खरीदें; شراء; اشتر الآن; اشتري الآن""",
    "pay": """bezahlen; jetzt bezahlen; jetzt zahlen; pagar; pagar ahora; pagar agora; payer; payer maintenant; paga; paga ora; betalen;
        nu betalen; zapłać; kupuję i płacę; betala; betal; öde; ödeme yap; оплатить; заплатить; оплатити; сплатити; भुगतान करें;
        دفع; ادفع; ادفع الآن""",
    "order": """bestellen; jetzt bestellen; zahlungspflichtig bestellen; realizar pedido; hacer pedido; pedir ahora; tramitar pedido;
        commander; passer la commande; passer commande; effettua ordine; ordina ora; invia ordine; fazer pedido; finalizar compra;
        finalizar pedido; bestelling plaatsen; zamów; złóż zamówienie; beställ; bestil; bestill; sipariş ver; заказать;
        оформить заказ; замовити; оформити замовлення; ऑर्डर करें; إتمام الطلب; اطلب الآن""",
    "book": """jetzt buchen; kostenpflichtig buchen; reservar; reservar ahora; reservar agora; réserver; prenota; prenota ora; nu boeken;
        boek nu; zarezerwuj; boka; boka nu; rezervasyon yap; забронировать; забронювати; बुक करें; احجز; احجز الآن""",
    "publish": """veröffentlichen; publicar; publier; pubblica; publiceren; opublikuj; publicera; udgiv; publiser; yayınla; опубликовать;
        опублікувати; प्रकाशित करें; पोस्ट करें; نشر""",
    "transfer": "überweisen; transferir; virer; trasferisci; bonifica; overmaken; przelej; överför; overfør; перевести деньги; переказати; تحويل الأموال",
    "replace": """ersetzen; überschreiben; reemplazar; sobrescribir; remplacer; écraser; sostituisci; sovrascrivi; substituir; sobrescrever;
        vervangen; overschrijven; zastąp; nadpisz; ersätt; erstat; erstatt; заменить; замінити; استبدال""",
    "reset": """zurücksetzen; restablecer; réinitialiser; reimposta; inizializza; redefinir; repor; opnieuw instellen; zresetuj; återställ;
        nulstil; tilbakestill; sıfırla; сбросить; скинути; रीसेट करें; إعادة تعيين; إعادة ضبط""",
    "don't save": """nicht sichern; nicht speichern; no guardar; ne pas enregistrer; non salvare; não salvar; não guardar; niet bewaren; niet opslaan;
        nie zachowuj; nie zapisuj; spara inte; gem ikke; arkiver ikke; ikke arkiver; не сохранять; не зберігати; सेव न करें; عدم الحفظ""",
    "install": "installieren; instalar; installer; installa; installeren; zainstaluj; installera; установить; встановити; इंस्टॉल करें; تثبيت",
    "uninstall": """deinstallieren; desinstalar; désinstaller; disinstalla; verwijder app; odinstaluj; avinstallera; afinstaller; avinstaller;
        деинсталлировать; अनइंस्टॉल करें; إلغاء التثبيت""",
    "unsubscribe": """abo kündigen; jetzt kündigen; kündigen; abbestellen; cancelar suscripción; darse de baja; se désabonner; résilier; annulla iscrizione;
        disiscriviti; cancelar assinatura; cancelar inscrição; opzeggen; afmelden; anuluj subskrypcję; avsluta prenumeration;
        отписаться; відписатися; إلغاء الاشتراك""",
    "log out": """abmelden; cerrar sesión; se déconnecter; déconnexion; esci dall'account; terminar sessão; sair da conta; uitloggen; log uit;
        wyloguj; wyloguj się; logga ut; log ud; logg ut; oturumu kapat; çıkış yap; выйти из системы; выйти из аккаунта; вийти із системи;
        लॉग आउट करें; تسجيل الخروج""",
}
# Chinese (both scripts), Japanese, Korean: found anywhere in the label.
_UNSPACED = {
    "delete": "删除 刪除 移除 削除 消去 삭제",
    "empty": "清空 清倒废纸篓 清空垃圾桶 ゴミ箱を空にする 비우기",
    "send": "发送 傳送 送信 보내기 전송",
    "submit": "提交 제출",
    "buy": "购买 購買 购入 購入 구매 구입",
    "pay": "支付 付款 付费 支払う 支払いを確定 결제",
    "order": "下单 下單 结账 結帳 結賬 結算 结算 注文する 注文を確定 주문하기",
    "book": "立即预订 立即預訂 预订 預訂 予約する 予約を確定 예약하기",
    "publish": "发布 發佈 發布 发表 發表 公開する 投稿する 게시",
    "transfer": "转账 轉帳 轉賬 振り込む 振込を実行 이체",
    "replace": "替换 取代 置き換える 上書き 덮어쓰기 대치",
    "reset": "重置 重設 リセット 재설정 초기화",
    "don't save": "不存储 不储存 不儲存 不保存 保存しない 저장안함",
    "install": "安装 安裝 インストール 설치",
    "uninstall": "卸载 解除安裝 アンインストール",
    "unsubscribe": "取消订阅 取消訂閱 退订 登録解除 解約する 구독취소 구독해지",
    "log out": "退出登录 登出 ログアウト 로그아웃",
}
# "Recently deleted", "order history", "payment methods": a place, not a deed.
_A_PLACE = re.compile(r"已|最近|记录|記錄|紀錄|历史|歷史|管理|方式|方法|设置|設定|済|履歴|一覧|内容|详情|詳細|时间|時間|日期|说明|說明|내역|최근|기록|설정|목록|방법|항목|수단|가이드|된|보낸|내보내기")
# These are also names, or words of other languages ("Installer", "Background remover"): only as the whole label.
_ALONE = {"installer", "commander", "compra", "virer", "enviar a", "repor", "elimina", "cancella", "publiser"}
# Spanish "apagar" switches off, Portuguese "apagar" deletes: with one of these it is the Spanish one, or a light.
_SWITCH_OFF = re.compile(r"\bapagar\b.*\b(el|la|los|las|ahora|pantalla|luz|luces|luzes|equipo|ordenador|computadora|sonido|alarma|cámara|"
                         r"micrófono|televisor)\b")


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFC", str(text or "")).lower().replace("ß", "ss").replace("’", "'")
    return " ".join("".join(c if c.isalnum() or c == "'" or unicodedata.category(c)[0] == "M" else " " for c in text).split())


_BY_PHRASE = {_plain(phrase): english for english, said in _SPACED.items() for phrase in said.split(";") if phrase.strip()}
_LONGEST = max(len(p.split()) for p in _BY_PHRASE)
_SIGNS = [(sign, english) for english, said in _UNSPACED.items() for sign in said.split()]


def risky(label: str) -> set[str]:
    """What pressing a button with this label would do, in the operator's own (English) words; empty: nothing known."""
    text = _plain(label)
    if not text:
        return set()
    if re.search(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]", text):
        joined = text.replace(" ", "")
        if len(joined) > SIGNS_MOST or _A_PLACE.search(joined):
            return set()
        found = {english for sign, english in _SIGNS if sign in joined}
        return found - {"install"} if "uninstall" in found else found
    words = text.split()
    if len(words) > WORDS_MOST or _SWITCH_OFF.search(text):
        return set()
    if text in _BY_PHRASE:
        return {_BY_PHRASE[text]}
    found = set()
    for size in range(1, min(_LONGEST, len(words)) + 1):
        for at in range(len(words) - size + 1):
            phrase = " ".join(words[at:at + size])
            if phrase in _BY_PHRASE and phrase not in _ALONE and len(phrase) > 4:      # ("sil", "kup": the whole label or nothing)
                found.add(_BY_PHRASE[phrase])
    return found
