"""Printers window for the Mac app (0.10.x): ``ui/printers.html`` in a WKWebView. The page's
JavaScript posts ``{"id", "method", "params"}`` (JSON) to the ``mm`` message handler; this
runs ``PrintersApi.call`` (slow ones on a thread) and answers ``window.mmResolve(id, result)``.
The Windows app shows the same page with pywebview. See print-agent.md § Printers window.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

import objc
from AppKit import (
    NSApplication,
    NSBackingStoreBuffered,
    NSWindow,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskMiniaturizable,
    NSWindowStyleMaskResizable,
    NSWindowStyleMaskTitled,
)
from Foundation import NSURL, NSMakeRect, NSMakeSize, NSObject
from PyObjCTools import AppHelper
from WebKit import WKUserContentController, WKWebView, WKWebViewConfiguration

# Methods that wait on the network, a printer or a helper child: never on the main thread.
SLOW_METHODS = {"connect", "discover", "test_new", "test_page"}


def page_path() -> Path:
    return Path(__file__).resolve().parent / "ui" / "printers.html"


class _MessageHandler(NSObject, protocols=[objc.protocolNamed("WKScriptMessageHandler")]):
    def initWithOwner_(self, owner):
        self = objc.super(_MessageHandler, self).init()
        if self is None:
            return None
        self.owner = owner
        return self

    def userContentController_didReceiveScriptMessage_(self, _controller, message):
        self.owner.handle(str(message.body()))


class _WindowDelegate(NSObject):
    def initWithOwner_(self, owner):
        self = objc.super(_WindowDelegate, self).init()
        if self is None:
            return None
        self.owner = owner
        return self

    def windowWillClose_(self, _note):
        self.owner.closed()


class PrintersWindow:
    """One window per app. ``show(mode)`` opens it (or brings it to the front) on the
    printers list, ``"add"`` or ``"connect"``."""

    def __init__(self, api, log=print):
        self.api = api
        self.log = log
        self.window = None
        self.webview = None
        self._handler = None
        self._delegate = None

    def show(self, mode: str = "") -> None:
        app = NSApplication.sharedApplication()
        if self.window is None:
            self._build(mode)
        elif mode:
            self._js(f"window.mmOpen({json.dumps(mode)})")
        app.activateIgnoringOtherApps_(True)
        self.window.makeKeyAndOrderFront_(None)

    def _build(self, mode: str) -> None:
        style = (
            NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
            | NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable
        )
        window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 820, 680), style, NSBackingStoreBuffered, False
        )
        window.setTitle_("MeelMate Print — Printers")
        window.setMinSize_(NSMakeSize(520, 420))
        window.setReleasedWhenClosed_(False)
        window.center()

        controller = WKUserContentController.alloc().init()
        self._handler = _MessageHandler.alloc().initWithOwner_(self)
        controller.addScriptMessageHandler_name_(self._handler, "mm")
        config = WKWebViewConfiguration.alloc().init()
        config.setUserContentController_(controller)
        webview = WKWebView.alloc().initWithFrame_configuration_(
            window.contentView().bounds(), config
        )
        webview.setAutoresizingMask_(2 | 16)  # width + height sizable
        window.contentView().addSubview_(webview)

        page = page_path()
        url = NSURL.fileURLWithPath_(str(page))
        if mode:
            url = NSURL.URLWithString_(f"{url.absoluteString()}#{mode}")
        webview.loadFileURL_allowingReadAccessToURL_(url, NSURL.fileURLWithPath_(str(page.parent)))

        self._delegate = _WindowDelegate.alloc().initWithOwner_(self)
        window.setDelegate_(self._delegate)
        self.window, self.webview = window, webview
        self.log("printers window opened")

    def closed(self) -> None:
        """Drop the web view (its 2 s refresh stops); the next show() builds a new one."""
        if self.webview is not None:
            self.webview.configuration().userContentController().removeScriptMessageHandlerForName_("mm")
        self.window = self.webview = self._handler = self._delegate = None

    # --- bridge -------------------------------------------------------------------------------

    def handle(self, body: str) -> None:
        try:
            msg = json.loads(body)
            call_id = int(msg["id"])
            method = str(msg.get("method") or "")
            params = msg.get("params") or {}
        except (ValueError, KeyError, TypeError):
            return
        if method == "hello":
            self.log(f"printers window ready: {params.get('drawn', 0)} printer(s) drawn")
        if method in SLOW_METHODS:
            def work():
                result = self.api.call(method, params)
                AppHelper.callAfter(self._resolve, call_id, result)

            threading.Thread(target=work, daemon=True).start()
        else:
            self._resolve(call_id, self.api.call(method, params))

    def _resolve(self, call_id: int, result: dict) -> None:
        self._js(f"window.mmResolve({call_id}, {json.dumps(result)})")

    def _js(self, script: str) -> None:
        if self.webview is not None:
            self.webview.evaluateJavaScript_completionHandler_(script, None)
