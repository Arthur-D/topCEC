const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

class FakeElement {
    constructor(localName = "", parent = null) {
        this.localName = localName;
        this.parent = parent;
        this.children = [];
        this.attributes = new Map();
        this.shadowRoot = null;
        this.isConnected = true;
        this.paused = true;
        this.ended = false;
    }

    append(child) {
        child.parent = this;
        this.children.push(child);
        return child;
    }

    attachShadow() {
        return new FakeShadowRoot(this);
    }

    querySelectorAll() {
        const result = [];
        for (const child of this.children) {
            result.push(child);
            result.push(...child.querySelectorAll());
        }
        return result;
    }

    setAttribute(name, value) {
        this.attributes.set(name, value);
    }

    getAttribute(name) {
        return this.attributes.get(name) ?? null;
    }

    removeAttribute(name) {
        this.attributes.delete(name);
    }
}

class FakeShadowRoot extends FakeElement {
    constructor(host) {
        super();
        this.host = host;
    }
}

class FakeDocument extends FakeElement {
    constructor() {
        super();
        this.documentElement = new FakeElement("html", this);
        this.listeners = new Map();
    }

    addEventListener(name, listener) {
        this.listeners.set(name, listener);
    }

    dispatchEvent(event) {
        this.listeners.get(event.type)?.(event);
    }
}

const document = new FakeDocument();
const messageListeners = [];
const chrome = {
    runtime: {
        onMessage: {
            addListener(listener) {
                messageListeners.push(listener);
            }
        }
    }
};
const context = {
    chrome,
    console,
    Date: {now: () => 0x123456789},
    Math: {random: () => 0.25},
    document,
    Event: class {
        constructor(type) {
            this.type = type;
        }
    },
    Element: FakeElement,
    WeakRef,
    Reflect
};
vm.createContext(context);

const root = path.resolve(__dirname, "..");
vm.runInContext(fs.readFileSync(
    path.join(root, "chromium-extension/video-main.js"), "utf8"), context);
vm.runInContext(fs.readFileSync(
    path.join(root, "chromium-extension/video.js"), "utf8"), context);

const host = document.append(new FakeElement("div", document));
const closed = host.attachShadow({mode: "closed"});
const video = closed.append(new FakeElement("video", closed));
video.paused = false;

function videoState() {
    let response;
    messageListeners[0]("topcec-video-state", null, value => {
        response = value;
    });
    return response.playing;
}

assert.equal(videoState(), true);
video.paused = true;
assert.equal(videoState(), false);
video.paused = false;
host.isConnected = false;
assert.equal(videoState(), false);
