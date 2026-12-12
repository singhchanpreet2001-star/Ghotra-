/** M5 helpers: device name, passkeys (WebAuthn), Web Push subscription, installed-app detection. */
import { startAuthentication, startRegistration } from "@simplewebauthn/browser";
import { api, type PasskeyOptions, type PasskeyProof } from "./api";

export function deviceName(): string {
  const ua = navigator.userAgent;
  const os = /iPhone/.test(ua)
    ? "iPhone"
    : /iPad/.test(ua)
      ? "iPad"
      : /Android/.test(ua)
        ? "Android"
        : /Windows/.test(ua)
          ? "Windows"
          : /Mac OS/.test(ua)
            ? "Mac"
            : "Linux";
  const browser = /Edg\//.test(ua) ? "Edge" : /Chrome\//.test(ua) ? "Chrome" : /Firefox\//.test(ua) ? "Firefox" : /Safari\//.test(ua) ? "Safari" : "browser";
  return `${os} · ${browser}${installed() ? " (app)" : ""}`;
}

export function installed(): boolean {
  return window.matchMedia?.("(display-mode: standalone)").matches || (navigator as unknown as { standalone?: boolean }).standalone === true;
}

export const passkeysSupported = () => typeof window.PublicKeyCredential !== "undefined" && window.isSecureContext;

export async function passkeyProof(o: PasskeyOptions): Promise<PasskeyProof> {
  const credential = await startAuthentication({ optionsJSON: o.options });
  return { challenge_id: o.challenge_id, credential };
}

export async function registerPasskey(name: string) {
  const o = await api.passkeyOptions();
  const credential = await startRegistration({ optionsJSON: o.options });
  return api.addPasskey({ challenge_id: o.challenge_id, credential }, name);
}

export const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && window.isSecureContext;

function keyBytes(b64url: string): Uint8Array<ArrayBuffer> {
  const pad = "=".repeat((4 - (b64url.length % 4)) % 4);
  const raw = atob((b64url + pad).replace(/-/g, "+").replace(/_/g, "/"));
  const out = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

export async function currentPushEndpoint(): Promise<string | null> {
  if (!pushSupported()) return null;
  const reg = await navigator.serviceWorker.getRegistration();
  return (await reg?.pushManager.getSubscription())?.endpoint ?? null;
}

export async function enablePush(publicKey: string): Promise<void> {
  const perm = await Notification.requestPermission();
  if (perm !== "granted") throw new Error("Meldingen zijn niet toegestaan in de browser.");
  const reg = await navigator.serviceWorker.ready;
  const sub =
    (await reg.pushManager.getSubscription()) ??
    (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(publicKey) }));
  await api.pushSubscribe(sub.toJSON(), deviceName());
}

export async function disablePush(): Promise<void> {
  const reg = await navigator.serviceWorker.getRegistration();
  const sub = await reg?.pushManager.getSubscription();
  if (sub) {
    await api.pushUnsubscribe(sub.endpoint).catch(() => {});
    await sub.unsubscribe();
  }
}

export function registerServiceWorker(): void {
  if ("serviceWorker" in navigator && window.isSecureContext) {
    window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
  }
}
