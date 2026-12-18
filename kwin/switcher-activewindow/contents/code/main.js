// Класс активного окна -> switcher-daemon (правила по программам).
workspace.windowActivated.connect(w => {
    if (w) {
        callDBus("net.local.Switcher", "/net/local/Switcher", "net.local.Switcher",
                 "ActiveWindow", w.resourceClass);
    }
});
