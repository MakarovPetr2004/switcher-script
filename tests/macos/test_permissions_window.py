import pytest
from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication, QEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QLabel

from switcher.macos.permissions import Permissions
from switcher.ui.macos.permissions_window import PermissionsWindow

ADD_HINT = "Если MSwitcher нет в списке, нажмите «+» и выберите его в «Программах»"
MOVE = "Перенесите MSwitcher в «Программы» и откройте оттуда"


class System:
    """Ответы системы и запись того, что окно у неё попросило."""

    def __init__(self):
        self.permissions = Permissions(accessibility=False, input_monitoring=False)
        self.missing = []
        self.location = True
        self.checks = 0
        self.calls = []
        self.restarts = True
        self.working = False

    def check(self):
        self.checks += 1
        return self.permissions

    def restart(self):
        self.calls.append("restart")
        return self.restarts

    def grant(self, accessibility=True, input_monitoring=True):
        self.permissions = Permissions(accessibility, input_monitoring)


@pytest.fixture
def system():
    return System()


def make_window(system):
    window = PermissionsWindow(
        check=system.check,
        request=lambda kind: system.calls.append(("request", kind)),
        open_settings=lambda kind: system.calls.append(("settings", kind)),
        missing_layouts=lambda: system.missing,
        location_ok=lambda: system.location,
        restart=system.restart,
        working=lambda: system.working,
    )
    window.emitted = []
    window.ready.connect(lambda: window.emitted.append(True))
    return window


@pytest.fixture
def window(qapp, system):
    window = make_window(system)
    yield window
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def visible_texts(window):
    return [label.text() for label in window.findChildren(QLabel)
            if label.isVisibleTo(window) and label.text()]


def test_window_asks_for_both_permissions(window):
    window.refresh()
    assert visible_texts(window) == [
        "MSWITCHER",
        "Чтобы исправлять слова, нужны два разрешения",
        "○", "Универсальный доступ — печатать исправление", ADD_HINT,
        "○", "Мониторинг ввода — видеть нажатия", ADD_HINT,
        "Нажатия не сохраняются и никуда не отправляются",
        "После второго разрешения macOS попросит перезапустить MSwitcher — согласитесь",
    ]
    assert window.emitted == []


def test_window_marks_granted_permission(window, system):
    system.grant(input_monitoring=False)
    window.refresh()
    granted, denied = window.rows["accessibility"], window.rows["input_monitoring"]
    assert granted.mark.text() == "✓"
    assert granted.button.isHidden() and granted.hint.isHidden()
    assert denied.mark.text() == "○"
    assert not denied.button.isHidden() and not denied.hint.isHidden()

    system.grant(accessibility=False)  # право отобрали
    window.refresh()
    assert granted.mark.text() == "○"
    assert not granted.button.isHidden() and not granted.hint.isHidden()


def test_window_shows_all_done_and_waits_for_human(window, system):
    """Человек мог ещё не закончить в системных настройках: само окно не закрывается."""
    window.show()
    system.grant()
    window.refresh()
    assert window.close_button.isHidden()  # права есть, а перехват ещё не работает
    system.working = True
    window.refresh()
    assert window.isVisible()
    assert visible_texts(window) == [
        "MSWITCHER", "Всё готово",
        "✓", "Универсальный доступ — печатать исправление",
        "✓", "Мониторинг ввода — видеть нажатия",
        "Нажатия не сохраняются и никуда не отправляются",
        "Если macOS предложит перезапустить MSwitcher, согласитесь",
    ]
    assert window.close_button.text() == "Закрыть"
    window.close_button.click()
    assert not window.isVisible() and not window.timer.isActive()


@pytest.mark.parametrize("lost", ["accessibility", "input_monitoring", "layout", "location", "tap"])
def test_done_window_returns_to_usual_look(window, system, lost):
    system.grant()
    system.working = True
    window.refresh()
    assert not window.close_button.isHidden()
    if lost == "layout":
        system.missing = ["ru"]
    elif lost == "location":
        system.location = False
    elif lost == "tap":
        system.working = False
    else:
        system.grant(**{lost: False})
    window.refresh()
    assert not window.close_button.isVisibleTo(window)
    texts = visible_texts(window)
    assert "Всё готово" not in texts
    if lost != "location":
        assert "Чтобы исправлять слова, нужны два разрешения" in texts


def test_success_forgets_failed_restart(window, system):
    system.grant()
    system.restarts = False
    window.offer_restart()
    window.restart_button.click()
    system.working = True
    window.refresh()
    assert window.restart_button.isHidden() and window.restart_hint.isHidden()
    system.working = False
    window.refresh()
    assert window.restart_button.isHidden()  # о новой неудаче ещё не сообщали


def test_ready_is_emitted_again_after_success(window, system):
    system.grant()
    window.refresh()
    system.working = True
    window.refresh()
    assert window.emitted == [True]
    system.working = False
    system.grant(accessibility=False)
    window.refresh()
    system.grant()
    window.refresh()
    assert window.emitted == [True, True]


@pytest.mark.parametrize("kind", ["accessibility", "input_monitoring"])
def test_open_requests_then_shows_settings(window, system, kind):
    window.refresh()
    assert window.rows[kind].button.text() == "Открыть"
    assert system.calls == []
    window.rows[kind].button.click()
    assert system.calls == [("request", kind), ("settings", kind)]


def test_window_offers_restart(window, system):
    system.grant(accessibility=False)
    window.refresh()
    assert window.restart_button.isHidden()  # о неудаче перехвата ещё не сообщали

    system.grant()
    window.offer_restart()
    assert not window.restart_button.isHidden()
    assert window.restart_button.text() == "Перезапустить"
    window.restart_button.click()
    assert system.calls == ["restart"]

    system.grant(input_monitoring=False)  # без права перезапуск не поможет
    window.refresh()
    assert window.restart_button.isHidden()


def test_window_explains_failed_restart(window, system):
    hint = "Закройте MSwitcher и откройте его снова"
    system.grant()
    window.offer_restart()
    window.restart_button.click()
    assert hint not in visible_texts(window)
    system.restarts = False
    window.restart_button.click()
    assert hint in visible_texts(window)
    window.refresh()
    assert hint in visible_texts(window)  # таймер подсказку не прячет

    system.grant(input_monitoring=False)
    window.refresh()
    system.grant()
    window.offer_restart()
    assert hint not in visible_texts(window)  # новая неудача — новая попытка


@pytest.mark.parametrize(("missing", "lines"), [
    (["ru"], ["Добавьте раскладку «Русская» в настройках клавиатуры"]),
    (["us"], ["Добавьте раскладку «ABC» в настройках клавиатуры"]),
    (["us", "ru"], ["Добавьте раскладку «ABC» в настройках клавиатуры",
                    "Добавьте раскладку «Русская» в настройках клавиатуры"]),
])
def test_window_names_missing_layout(window, system, missing, lines):
    system.grant()
    system.missing = missing
    window.refresh()
    assert "\n".join(lines) in visible_texts(window)
    assert window.emitted == []

    system.missing = []
    window.refresh()
    assert window.layouts_label.isHidden()
    assert window.emitted == [True]


def test_window_outside_applications(window, system):
    system.grant()
    system.missing = ["ru"]
    system.location = False
    window.offer_restart()
    assert visible_texts(window) == ["MSWITCHER", MOVE]
    assert not window.restart_button.isVisibleTo(window)
    assert window.emitted == []


def test_ready_emitted_once(window, system):
    window.refresh()
    assert window.emitted == []
    system.grant()
    window.refresh()
    window.refresh()
    system.grant(accessibility=False)
    window.refresh()
    system.grant()
    window.refresh()
    assert window.emitted == [True]


def test_timer_runs_only_while_visible(window, system):
    assert system.checks == 0
    assert window.timer.interval() == 1000
    assert not window.timer.isActive()
    window.timer.setInterval(5)
    window.show()
    assert window.timer.isActive()
    assert window.rows["accessibility"].mark.text() == "○"
    system.grant()
    assert QTest.qWaitForWindowExposed(window)
    QTest.qWait(50)
    assert window.rows["accessibility"].mark.text() == "✓"
    assert window.emitted == [True]
    window.hide()
    assert not window.timer.isActive()
    checks = system.checks
    QTest.qWait(30)
    assert system.checks == checks


def test_ready_receiver_may_close_window(window, system):
    window.ready.connect(window.close)
    window.show()
    system.grant()
    window.timer.timeout.emit()
    assert not window.isVisible()
    assert not window.timer.isActive()


def test_ready_on_show_may_close_window(window, system):
    """Всё выдано ещё до показа: закрытое получателем окно права больше не опрашивает."""
    window.ready.connect(window.close)
    system.grant()
    window.show()
    QCoreApplication.processEvents()
    assert window.emitted == [True]
    assert not window.isVisible()
    assert not window.windowHandle().isVisible()  # закрытое внутри showEvent осталось бы на экране
    assert not window.timer.isActive()


def test_ready_waits_until_window_is_shown(window, system):
    system.grant()
    window.show()
    assert window.emitted == []
    assert window.rows["accessibility"].mark.text() == "✓"  # вид готов уже к показу
    QCoreApplication.processEvents()
    assert window.emitted == [True]


def test_hidden_before_ready_emits_on_next_show(window, system):
    system.grant()
    window.show()
    window.hide()
    QCoreApplication.processEvents()
    assert window.emitted == []
    window.show()
    QCoreApplication.processEvents()
    assert window.emitted == [True]


def test_permission_lost_before_ready(window, system):
    system.grant()
    window.show()
    system.grant(accessibility=False)
    QCoreApplication.processEvents()
    assert window.emitted == []
    assert window.rows["accessibility"].mark.text() == "○"
    system.grant()
    window.refresh()
    assert window.emitted == [True]


@pytest.mark.usefixtures("qapp")
def test_window_deleted_before_ready(system, monkeypatch):
    errors = []
    monkeypatch.setattr("sys.excepthook", lambda *args: errors.append(args))
    window = make_window(system)
    emitted = window.emitted
    system.grant()
    window.show()
    sip.delete(window)
    QCoreApplication.processEvents()
    assert emitted == []
    assert errors == []


def test_lost_permission_cancels_restart_offer(window, system):
    system.grant()
    window.offer_restart()
    system.grant(input_monitoring=False)
    window.refresh()
    system.grant()  # право вернули: о новой неудаче перехвата ещё не сообщали
    window.refresh()
    assert window.restart_button.isHidden()
    window.offer_restart()
    assert not window.restart_button.isHidden()


def test_long_texts_fit(window, system):
    system.missing = ["us", "ru"]
    window.show()
    heights = set()
    for location, permissions in ((True, (False, False)), (True, (True, True)),
                                  (False, (False, False))):
        system.location = location
        system.grant(*permissions)
        window.refresh()
        QCoreApplication.processEvents()
        heights.add(window.height())
        for label in window.findChildren(QLabel):
            if label.isVisibleTo(window) and label.wordWrap():
                assert label.height() >= label.heightForWidth(label.width()), label.text()
                assert label.mapTo(window, label.rect().bottomRight()).y() < window.height()
    assert len(heights) == 3  # высота следует за содержимым
