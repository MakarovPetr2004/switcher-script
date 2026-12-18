// Активное окно -> switcher-daemon (правила по программам): класс и признак полноэкранности.
// Окна нет (экран блокировки, рабочий стол) — пустой класс: демон сбросит слово и режим.
let watched = null;

function report() {
    const w = workspace.activeWindow;
    callDBus("net.local.Switcher", "/net/local/Switcher", "net.local.Switcher",
             "ActiveWindow", w ? String(w.resourceClass) : "", w ? !!w.fullScreen : false);
}

workspace.windowActivated.connect(w => {
    if (watched) {
        try {
            watched.fullScreenChanged.disconnect(report);
        } catch (e) {
            // окно уже закрыто
        }
    }
    watched = w;
    if (w) {
        w.fullScreenChanged.connect(report);
    }
    report();
});
