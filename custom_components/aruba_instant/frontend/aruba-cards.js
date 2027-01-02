// Copyright 2026 MixasikM (https://github.com/MixasikM/ha-aruba-instant)
// SPDX-License-Identifier: Apache-2.0
/**
 * Built-in Lovelace Cards for Aruba Instant / AOS Wi-Fi (Home Assistant 2026.11+)
 *
 * Cards registered:
 *  1. aruba-cluster-card       - Cluster / Site overview, throughput, SSIDs & AP health
 *  2. aruba-ap-card            - Read-only Access Point RF, CPU/RAM & Ethernet uplink card
 *  3. aruba-qr-code-card       - Read-only Wi-Fi QR kiosk card (legacy alias: aruba-guest-qr-card)
 *  4. aruba-guest-control-card - Admin Guest Wi-Fi switch, password rotation & guest list
 *  5. aruba-clients-card       - Read-only connected Wi-Fi clients card
 *  6. aruba-bandwidth-card     - Read-only per-SSID and top client bandwidth card
 */

const DOMAIN = "aruba_instant";
const UNSAFE_PW_CHARS_RE = /[\r\n"'\\;|?]/;

const EN_FALLBACK = {
  cluster_card_default: "Aruba Wi-Fi Cluster",
  guest_qr_default: "Guest Wi-Fi",
  guest_ctrl_default: "Guest Wi-Fi Control",
  online: "Online",
  offline: "Offline",
  conductor: "Master",
  clients: "Clients",
  guests: "Guests",
  throughput_in: "In",
  throughput_out: "Out",
  ssids: "Wireless Networks",
  access_points: "Access Points",
  cpu: "CPU",
  ram_free: "Free RAM",
  uplink: "Uplink",
  channel: "Channel",
  utilization: "Channel utilization",
  tx_power: "TX",
  noise_floor: "Noise",
  interfering: "Neighboring APs",
  rogue: "Rogue APs",
  update_available: "Update available",
  uptime: "Uptime",
  unit_day: "d",
  unit_hour: "h",
  unit_min: "m",
  degraded_uplink: "Degraded Ethernet uplink negotiated",
  scan_to_connect: "Scan with your phone camera to connect",
  guest_off_title: "Guest Wi-Fi is turned off",
  guest_off_sub: "Ask the host to enable Guest Wi-Fi when needed.",
  network_label: "Network",
  password_label: "Password",
  copy: "Copy",
  copied: "Copied!",
  wifi_status: "Broadcast",
  active: "Active",
  disabled: "Off",
  toggle_on: "ON",
  toggle_off: "OFF",
  rotate_random: "New random password",
  confirm_rotate: "Confirm rotation?",
  cancel: "Cancel",
  rotating: "Updating...",
  rotated_ok: "Guest Wi-Fi password rotated.",
  custom_pw_placeholder: "New password (8–63 ASCII chars)",
  apply_pw: "Save",
  pw_saved_ok: "Password updated on Aruba.",
  pw_err_len: "Password must be 8–63 printable ASCII characters.",
  pw_err_chars: "Avoid quotes, backslash, ; | or ? characters.",
  write_controls_hint:
    "Read-only mode: enable 'AP & SSID write controls' in Aruba Instant Options to toggle or rotate Guest Wi-Fi.",
  non_guest_rotation_hint:
    "Password rotation is locked for non-guest SSIDs. Enable 'Allow non-guest password rotation' in card settings if this is your guest network.",
  no_hub_found: "No Aruba Instant hub found in Home Assistant.",
  no_ap_found: "Select an Aruba Access Point in card settings.",
  no_qr_found:
    "No Wi-Fi QR entity found. Ensure a guest SSID exists or select an SSID under Additional SSIDs for Wi-Fi QR codes in Aruba Instant Options.",
  ed_hub: "Aruba Cluster / Site",
  ed_ap: "Access Point",
  ed_qr_entity: "Wi-Fi network (SSID)",
  ed_qr_enable_hint: "activates QR",
  badge_private_mac: "Private MAC",
  connected_guests_title: "Connected guests",
  no_guests_connected: "No guests currently connected.",
  exclude_guest_btn: "Not a guest",
  guest_excluded_ok: "Excluded from guest presence:",
  ed_show_guest_list: "Show connected devices list",
  excluded_guests_title: "Excluded (not guests)",
  restore_guest_btn: "Restore",
  guest_restored_ok: "Restored to guest presence:",
  clients_card_default: "Wi-Fi Clients",
  ed_group_by: "Group clients by",
  ed_show_offline: "Show offline (away) clients",
  ed_sort: "Sort clients by",
  group_ap: "AP",
  group_band: "Band",
  group_ssid: "SSID",
  no_clients_match: "No Wi-Fi clients match the current filters.",
  search_clients_placeholder: "Filter by name, MAC, or IP...",
  sort_bandwidth: "Bandwidth",
  sort_name: "Name",
  sort_signal: "Signal",
  sort_speed: "Speed",
  bandwidth_card_default: "Aruba Wi-Fi Bandwidth",
  bw_by_ssid: "Traffic by SSID",
  bw_top_clients: "Top Bandwidth Consumers",
  ed_hide_empty_ssids: "Hide empty SSIDs (0 clients)",
  ed_top_n: "Top clients to show",
  ed_title: "Custom card title (optional)",
  ed_subtitle: "Custom subtitle (optional)",
  ed_show_ssids: "Show SSID client breakdown",
  ed_show_aps: "Show Access Points list",
  ed_allow_more_info: "Open entity details on click",
  ed_compact: "Compact layout",
  ed_show_clients: "Show connected devices counter",
  ed_show_pw_chip: "Show password badge when enabled in integration options",
  ed_show_qr_preview: "Show compact QR code preview",
  ed_allow_non_guest: "Allow non-guest password rotation (for 'employee'-typed guest SSIDs)",
  ed_auto: "Auto-detect first available",
};

const SUPPORTED_I18N_LANGS = new Set(["en", "de", "ru", "nl", "fr", "pl", "es", "it"]);
const I18N_CACHE = { en: EN_FALLBACK };
const I18N_LOADING = new Map();
const I18N_LISTENERS = new Set();

function _detectScriptUrl() {
  try {
    if (typeof document !== "undefined") {
      if (document.currentScript && document.currentScript.src) {
        return document.currentScript.src;
      }
      const tag = document.querySelector('script[src*="aruba-cards.js"]');
      if (tag && tag.src) return tag.src;
    }
    if (typeof performance !== "undefined" && typeof performance.getEntriesByType === "function") {
      const entry = performance
        .getEntriesByType("resource")
        .find((item) => item && typeof item.name === "string" && item.name.includes("aruba-cards.js"));
      if (entry) return entry.name;
    }
  } catch (_err) {
    // Ignore restricted environment lookups and fall back to static path
  }
  return "";
}

const _SCRIPT_SRC = _detectScriptUrl();

function _resolveI18nUrl(lang) {
  let base = "/aruba_instant_static/i18n/";
  let query = "";
  if (_SCRIPT_SRC) {
    try {
      const origin = typeof window !== "undefined" && window.location ? window.location.href : undefined;
      const parsed = new URL(_SCRIPT_SRC, origin);
      const slashIdx = parsed.pathname.lastIndexOf("/");
      const dirPath = slashIdx >= 0 ? parsed.pathname.slice(0, slashIdx + 1) : "/";
      base = `${parsed.origin}${dirPath}i18n/`;
      query = parsed.search || "";
    } catch (_err) {
      base = "/aruba_instant_static/i18n/";
      query = "";
    }
  }
  return `${base}${lang}.json${query}`;
}

function resolveLang(hass) {
  const raw = String(hass?.locale?.language || hass?.language || "en").toLowerCase().trim();
  const match = raw.match(/^([a-z]{2})(?:$|[-_])/);
  const code = match ? match[1] : "en";
  return SUPPORTED_I18N_LANGS.has(code) ? code : "en";
}

function i18nSig(hass) {
  const lang = resolveLang(hass);
  return `${lang}:${Object.prototype.hasOwnProperty.call(I18N_CACHE, lang) ? 1 : 0}`;
}

function onI18nLoaded(listener) {
  I18N_LISTENERS.add(listener);
  return () => {
    I18N_LISTENERS.delete(listener);
  };
}

function ensureLangLoaded(lang) {
  if (lang === "en" || Object.prototype.hasOwnProperty.call(I18N_CACHE, lang)) {
    return I18N_CACHE[lang] || EN_FALLBACK;
  }
  if (I18N_LOADING.has(lang) || typeof fetch !== "function") {
    return null;
  }
  const promise = fetch(_resolveI18nUrl(lang), { credentials: "same-origin" })
    .then((resp) => (resp && resp.ok ? resp.json() : null))
    .then((data) => {
      if (data && typeof data === "object" && !Array.isArray(data)) {
        I18N_CACHE[lang] = data;
      } else {
        I18N_CACHE[lang] = EN_FALLBACK;
      }
      for (const fn of Array.from(I18N_LISTENERS)) {
        try {
          fn(lang);
        } catch (_err) {
          // Isolate per-card re-render failures
        }
      }
    })
    .catch(() => {
      I18N_CACHE[lang] = EN_FALLBACK;
    })
    .finally(() => {
      I18N_LOADING.delete(lang);
    });
  I18N_LOADING.set(lang, promise);
  return null;
}

function tr(hass, key) {
  const lang = resolveLang(hass);
  if (lang !== "en" && !Object.prototype.hasOwnProperty.call(I18N_CACHE, lang)) {
    ensureLangLoaded(lang);
  }
  const dict = I18N_CACHE[lang];
  return (dict && typeof dict[key] === "string" && dict[key]) || EN_FALLBACK[key] || key;
}

function esc(val) {
  if (val === null || val === undefined) return "";
  return String(val)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function isValidState(st) {
  return Boolean(st && st.state !== "unavailable" && st.state !== "unknown" && st.state !== "");
}

function numState(st, digits = null) {
  if (!isValidState(st)) return null;
  const n = Number(st.state);
  if (!Number.isFinite(n)) return null;
  return digits === null ? n : Number(n.toFixed(digits));
}

function formatUptimeFromIso(isoStr, hass) {
  if (!isoStr || isoStr === "unavailable" || isoStr === "unknown") return null;
  const bootMs = Date.parse(isoStr);
  if (!Number.isFinite(bootMs)) return null;
  const diffSec = Math.max(0, Math.floor((Date.now() - bootMs) / 1000));
  const d = Math.floor(diffSec / 86400);
  const h = Math.floor((diffSec % 86400) / 3600);
  const m = Math.floor((diffSec % 3600) / 60);
  const units = [tr(hass, "unit_day"), tr(hass, "unit_hour"), tr(hass, "unit_min")];
  if (d > 0) return `${d}${units[0]} ${h}${units[1]}`;
  if (h > 0) return `${h}${units[1]} ${m}${units[2]}`;
  return `${m}${units[2]}`;
}

function formatSpeedShort(mbps) {
  if (mbps === null || mbps === undefined) return "—";
  if (mbps >= 1000) {
    const g = mbps / 1000;
    return `${Number.isInteger(g) ? g : g.toFixed(1)}G`;
  }
  return `${mbps}M`;
}

function utilColor(pct) {
  if (pct === null || pct === undefined) return "var(--primary-color, #03a9f4)";
  if (pct >= 70) return "var(--error-color, #db4437)";
  if (pct >= 40) return "var(--warning-color, #ffa600)";
  return "var(--success-color, #43a047)";
}

function validatePassphraseClient(pw, hass) {
  if (typeof pw !== "string" || pw.length < 8 || pw.length > 63) {
    return tr(hass, "pw_err_len");
  }
  for (let i = 0; i < pw.length; i += 1) {
    const c = pw.charCodeAt(i);
    if (c < 0x20 || c > 0x7e) return tr(hass, "pw_err_len");
  }
  if (UNSAFE_PW_CHARS_RE.test(pw)) {
    return tr(hass, "pw_err_chars");
  }
  return null;
}

function fireMoreInfo(node, entityId) {
  if (!entityId) return;
  const ev = new CustomEvent("hass-more-info", {
    bubbles: true,
    composed: true,
    detail: { entityId },
  });
  node.dispatchEvent(ev);
}

function fireConfigChanged(node, config) {
  node.dispatchEvent(
    new CustomEvent("config-changed", {
      bubbles: true,
      composed: true,
      detail: { config },
    })
  );
}

/**
 * Discover Aruba Hubs, APs, SSIDs, and Guest QR bundles from hass.devices/entities
 * with automatic fallback to aruba_* entity_id conventions when registries are absent.
 */
function discoverArubaTopology(hass) {
  const states = hass?.states || {};
  const entitiesReg = hass?.entities || {};
  const devicesReg = hass?.devices || {};

  const hubs = [];
  const aps = [];
  const qrBundles = [];

  const entsByDevice = new Map();
  for (const [eid, meta] of Object.entries(entitiesReg)) {
    if (meta?.platform !== DOMAIN || !meta.device_id) continue;
    if (!entsByDevice.has(meta.device_id)) entsByDevice.set(meta.device_id, []);
    entsByDevice.get(meta.device_id).push(eid);
  }

  const escapeRe = (s) => String(s).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

  const pickBySuffix = (eids, domain, suffixes, translationKeys = []) => {
    if (translationKeys.length > 0) {
      const byTKey = eids.find(
        (e) =>
          e.startsWith(`${domain}.`) &&
          states[e] &&
          translationKeys.includes(entitiesReg[e]?.translation_key)
      );
      if (byTKey) return byTKey;
    }
    for (const suf of suffixes) {
      const exact = eids.find((e) => e.startsWith(`${domain}.`) && e.endsWith(suf) && states[e]);
      if (exact) return exact;
      const colRe = new RegExp(`${escapeRe(suf)}_\\d+$`);
      const collided = eids.find((e) => e.startsWith(`${domain}.`) && colRe.test(e) && states[e]);
      if (collided) return collided;
    }
    return null;
  };

  for (const dev of Object.values(devicesReg)) {
    const idents = Array.isArray(dev?.identifiers) ? dev.identifiers : [];
    const arubaIdent = idents.find((pair) => Array.isArray(pair) && pair[0] === DOMAIN);
    if (!arubaIdent) continue;
    const identVal = String(arubaIdent[1] || "");
    const devEids = entsByDevice.get(dev.id) || [];
    const label = (dev.name_by_user || dev.name || identVal).replace(/^Aruba\s+/i, "");

    if (identVal.startsWith("hub_")) {
      const entryId = identVal.slice(4);
      const ssidSensors = devEids
        .filter(
          (e) =>
            e.startsWith("sensor.") &&
            states[e] &&
            (entitiesReg[e]?.translation_key === "ssid_clients" ||
              /_ssid_.*_clients(?:_\d+)?$/.test(e))
        )
        .map((eid) => {
          const st = states[eid];
          const switchCandidate = eid
            .replace(/^sensor\./, "switch.")
            .replace(/_clients(_\d+)?$/, "_enabled$1");
          const switchBase = eid
            .replace(/^sensor\./, "switch.")
            .replace(/_clients(?:_\d+)?$/, "_enabled");
          const switchEid = states[switchCandidate]
            ? switchCandidate
            : states[switchBase]
              ? switchBase
              : null;
          const rawName =
            states[switchEid]?.attributes?.essid ||
            (st?.attributes?.friendly_name || eid)
              .replace(/^.*SSID\s+/i, "")
              .replace(/\s+(clients|Клиенты|Clients).*$/i, "")
              .trim();
          return {
            entity_id: eid,
            switch_entity_id: switchEid,
            name: rawName || eid,
            clients: numState(st, 0) ?? 0,
            active: switchEid ? states[switchEid].state === "on" : true,
          };
        });

      hubs.push({
        device_id: dev.id,
        entry_id: entryId,
        name: dev.name_by_user || dev.name || "Aruba Cluster",
        short_name: label,
        sw_version: dev.sw_version || null,
        model: dev.model || null,
        total_clients_eid: pickBySuffix(devEids, "sensor", ["_total_clients"], ["total_clients"]),
        master_ap_eid: pickBySuffix(devEids, "sensor", ["_master_ap"], ["master_ap"]),
        throughput_in_eid: pickBySuffix(
          devEids,
          "sensor",
          ["_throughput_in"],
          ["cluster_throughput_in"]
        ),
        throughput_out_eid: pickBySuffix(
          devEids,
          "sensor",
          ["_throughput_out"],
          ["cluster_throughput_out"]
        ),
        firmware_eid: pickBySuffix(devEids, "sensor", ["_firmware"], ["cluster_firmware"]),
        update_eid: pickBySuffix(
          devEids,
          "update",
          ["_firmware"],
          ["cluster_firmware_update"]
        ),
        ssids: ssidSensors,
      });
    } else if (identVal.startsWith("ap_")) {
      aps.push(buildApRecord(dev.id, dev.via_device_id || null, label, dev, devEids, states, pickBySuffix));
    }
  }

  // Fallback discovery purely from hass.states if device_registry is unpopulated
  if (hubs.length === 0) {
    for (const eid of Object.keys(states)) {
      const m = /^sensor\.(aruba_.+)_total_clients$/.exec(eid);
      if (!m) continue;
      const prefix = m[1];
      const ssidRe = new RegExp(`^sensor\\.${prefix}_ssid_(.+)_clients$`);
      const ssids = Object.keys(states)
        .map((k) => ({ k, match: ssidRe.exec(k) }))
        .filter((x) => x.match)
        .map(({ k, match }) => {
          const sw = `switch.${prefix}_ssid_${match[1]}_enabled`;
          return {
            entity_id: k,
            switch_entity_id: states[sw] ? sw : null,
            name: states[sw]?.attributes?.essid || match[1].replace(/_/g, " "),
            clients: numState(states[k], 0) ?? 0,
            active: states[sw] ? states[sw].state === "on" : true,
          };
        });
      hubs.push({
        device_id: prefix,
        entry_id: null,
        name: (states[eid]?.attributes?.friendly_name || prefix).replace(/\s+Total clients.*$/i, ""),
        short_name: prefix.replace(/^aruba_/, ""),
        sw_version: states[`sensor.${prefix}_firmware`]?.state || null,
        model: null,
        total_clients_eid: eid,
        master_ap_eid: states[`sensor.${prefix}_master_ap`] ? `sensor.${prefix}_master_ap` : null,
        throughput_in_eid: states[`sensor.${prefix}_throughput_in`] ? `sensor.${prefix}_throughput_in` : null,
        throughput_out_eid: states[`sensor.${prefix}_throughput_out`] ? `sensor.${prefix}_throughput_out` : null,
        firmware_eid: states[`sensor.${prefix}_firmware`] ? `sensor.${prefix}_firmware` : null,
        update_eid: states[`update.${prefix}_firmware`] ? `update.${prefix}_firmware` : null,
        ssids,
      });
    }
  }

  if (aps.length === 0) {
    for (const eid of Object.keys(states)) {
      const m = /^binary_sensor\.(aruba_.+)_online$/.exec(eid);
      if (!m) continue;
      const p = m[1];
      const candidateEids = Object.keys(states).filter(
        (k) =>
          k.startsWith(`sensor.${p}_`) ||
          k.startsWith(`binary_sensor.${p}_`)
      );
      const st = states[eid];
      const friendly = (st?.attributes?.friendly_name || p)
        .replace(/\s+(Online|В сети).*$/i, "")
        .replace(/^Aruba\s+/i, "");
      aps.push(
        buildApRecord(
          eid,
          hubs[0]?.device_id || null,
          friendly,
          { model: st?.attributes?.model, serial_number: st?.attributes?.serial_number },
          candidateEids,
          states,
          pickBySuffix
        )
      );
    }
  }

  // Discover all Guest Wi-Fi QR entities (supports _2 collisions, renamed entities, and guest-first ordering)
  for (const eid of Object.keys(states)) {
    const regMeta = entitiesReg[eid];
    const isRegQr =
      eid.startsWith("image.") &&
      regMeta?.platform === DOMAIN &&
      regMeta?.translation_key === "guest_wifi_qr";
    const slugMatch = /^image\.(aruba_.+)_qr_code(_\d+)?$/.exec(eid);
    if (!isRegQr && !slugMatch) continue;

    const baseSlug = slugMatch ? slugMatch[1] : null;
    const numSuf = slugMatch?.[2] || "";
    const st = states[eid];
    const devId = regMeta?.device_id || null;
    const hubEids = devId ? entsByDevice.get(devId) || [] : [];

    const findCompanion = (domain, suf, tKey) => {
      if (baseSlug) {
        const c1 = `${domain}.${baseSlug}_${suf}${numSuf}`;
        if (states[c1]) return c1;
        const c2 = `${domain}.${baseSlug}_${suf}`;
        if (states[c2]) return c2;
      }
      const targetProf = st?.attributes?.profile_name || st?.attributes?.essid;
      if (targetProf && hubEids.length > 0) {
        const hit = hubEids.find(
          (k) =>
            k.startsWith(`${domain}.`) &&
            (!tKey || entitiesReg[k]?.translation_key === tKey) &&
            (states[k]?.attributes?.profile_name === targetProf ||
              states[k]?.attributes?.essid === targetProf)
        );
        if (hit) return hit;
      }
      return null;
    };

    const swEid = findCompanion("switch", "enabled", "ssid_enabled");
    const clEid = findCompanion("sensor", "clients", "ssid_clients");
    const btnEid = findCompanion("button", "regenerate_password", "regenerate_guest_password");
    const friendlyParen = /\(([^()]+)\)\s*$/.exec(st?.attributes?.friendly_name || "")?.[1] || null;
    const essid =
      st?.attributes?.essid ||
      states[swEid]?.attributes?.essid ||
      friendlyParen ||
      (baseSlug ? baseSlug.replace(/^aruba_.*_ssid_/, "").replace(/_/g, " ") : eid);
    const profileName =
      st?.attributes?.profile_name ||
      states[swEid]?.attributes?.profile_name ||
      essid;
    const netType =
      st?.attributes?.network_type ||
      states[swEid]?.attributes?.network_type ||
      (btnEid ? "guest" : null);
    const isGuest = String(netType || "").toLowerCase() === "guest" || Boolean(btnEid);
    const matchHub = hubs.find((h) => h.device_id === devId) || hubs[0] || null;
    qrBundles.push({
      qr_entity_id: eid,
      switch_entity_id: swEid,
      clients_entity_id: clEid,
      regenerate_button_id: btnEid,
      essid,
      profile_name: profileName,
      network_type: netType,
      is_guest: isGuest,
      hub_device_id: matchHub?.device_id || devId || null,
      config_entry_id: matchHub?.entry_id || null,
    });
  }

  qrBundles.sort(
    (a, b) => Number(b.is_guest) - Number(a.is_guest) || a.essid.localeCompare(b.essid)
  );
  aps.sort((a, b) => Number(b.is_conductor) - Number(a.is_conductor) || a.name.localeCompare(b.name));
  return { hubs, aps, qrBundles };
}

function buildApRecord(id, hubDeviceId, label, devMeta, devEids, states, pickBySuffix) {
  const onlineEid = pickBySuffix(devEids, "binary_sensor", ["_online"], ["ap_online"]);
  const condEid = pickBySuffix(devEids, "binary_sensor", ["_conductor"], ["ap_conductor"]);
  const onlineSt = onlineEid ? states[onlineEid] : null;
  const isOnline = onlineSt ? onlineSt.state === "on" : false;
  const isCond =
    (condEid && states[condEid]?.state === "on") ||
    Boolean(onlineSt?.attributes?.is_conductor);

  const ipEid = pickBySuffix(devEids, "sensor", ["_ip_address"], ["ap_ip_address"]);
  const clientsEid = pickBySuffix(devEids, "sensor", ["_clients"], ["ap_clients"]);
  const cpuEid = pickBySuffix(devEids, "sensor", ["_cpu_utilization"], ["ap_cpu_utilization"]);
  const memEid = pickBySuffix(devEids, "sensor", ["_memory_free"], ["ap_memory_free"]);
  const upEid = pickBySuffix(devEids, "sensor", ["_uplink_speed"], ["ap_uplink_speed"]);
  const rxEid = pickBySuffix(devEids, "sensor", ["_rx_total"], ["ap_rx_total"]);
  const txEid = pickBySuffix(devEids, "sensor", ["_tx_total"], ["ap_tx_total"]);
  const tpInEid = pickBySuffix(devEids, "sensor", ["_throughput_in"], ["ap_throughput_in"]);
  const tpOutEid = pickBySuffix(devEids, "sensor", ["_throughput_out"], ["ap_throughput_out"]);
  const intfEid = pickBySuffix(devEids, "sensor", ["_interfering_aps"], ["ap_interfering_aps"]);
  const fwEid = pickBySuffix(devEids, "sensor", ["_firmware"], ["ap_firmware"]);
  const uptimeEid = pickBySuffix(devEids, "sensor", ["_uptime"], ["uptime"]);

  const bandSpec = (labelBand, bandKey, chSuf, utSuf, pwSuf, nfSuf) => {
    const chE = pickBySuffix(devEids, "sensor", [chSuf], [`channel_${bandKey}`]);
    const utE = pickBySuffix(devEids, "sensor", [utSuf], [`utilization_${bandKey}`]);
    const pwE = pickBySuffix(devEids, "sensor", [pwSuf], [`tx_power_${bandKey}`]);
    const nfE = pickBySuffix(devEids, "sensor", [nfSuf], [`noise_floor_${bandKey}`]);
    if (!chE && !utE && !pwE && !nfE) return null;
    const chVal = isValidState(states[chE]) ? states[chE].state : null;
    const utVal = numState(states[utE], 0);
    const pwVal = numState(states[pwE], 0);
    const nfVal = numState(states[nfE], 0);
    if (chVal === null && utVal === null && pwVal === null && nfVal === null && labelBand === "6 GHz") {
      return null;
    }
    return { band: labelBand, channel: chVal, util: utVal, tx_dbm: pwVal, noise_dbm: nfVal };
  };

  const radios = [
    bandSpec("5 GHz", "5ghz", "_5ghz_channel", "_5ghz_utilization", "_5ghz_tx_power", "_5ghz_noise_floor"),
    bandSpec("2.4 GHz", "2_4ghz", "_2_4ghz_channel", "_2_4ghz_utilization", "_2_4ghz_tx_power", "_2_4ghz_noise_floor"),
    bandSpec("6 GHz", "6ghz", "_6ghz_channel", "_6ghz_utilization", "_6ghz_tx_power", "_6ghz_noise_floor"),
  ].filter(Boolean);

  const upSt = upEid ? states[upEid] : null;
  const upMbps = numState(upSt, 0);
  const duplex = upSt?.attributes?.duplex || null;
  const crcErr = upSt?.attributes?.rx_crc_errors ?? null;
  const degraded =
    isOnline &&
    ((upMbps !== null && upMbps > 0 && upMbps < 1000) ||
      (duplex && String(duplex).toLowerCase() === "half"));

  return {
    device_id: id,
    hub_device_id: hubDeviceId,
    primary_entity_id: onlineEid || clientsEid || ipEid,
    name: label,
    online: isOnline,
    is_conductor: isCond,
    model: devMeta?.model || onlineSt?.attributes?.model || null,
    ip: (isValidState(states[ipEid]) && states[ipEid].state) || onlineSt?.attributes?.ip_address || null,
    firmware: (isValidState(states[fwEid]) && states[fwEid].state) || devMeta?.sw_version || null,
    uptime_iso: isValidState(states[uptimeEid]) ? states[uptimeEid].state : null,
    clients: numState(states[clientsEid], 0),
    cpu: numState(states[cpuEid], 0),
    mem_mb: numState(states[memEid], 0),
    uplink_mbps: upMbps,
    uplink_port: upSt?.attributes?.uplink_port || null,
    uplink_duplex: duplex,
    rx_crc_errors: crcErr,
    uplink_degraded: degraded,
    rx_gb: numState(states[rxEid], 2),
    tx_gb: numState(states[txEid], 2),
    tp_in_mbps: numState(states[tpInEid], 2),
    tp_out_mbps: numState(states[tpOutEid], 2),
    interfering_aps: numState(states[intfEid], 0),
    rogue_aps: states[intfEid]?.attributes?.rogue_aps ?? null,
    radios,
  };
}

const SHARED_STYLES = `
  :host {
    display: block;
  }
  ha-card {
    padding: 16px;
    box-sizing: border-box;
    color: var(--primary-text-color);
  }
  .hdr {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 14px;
  }
  .hdr-left {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }
  .icon-wrap {
    width: 38px;
    height: 38px;
    border-radius: 10px;
    background: rgba(24, 188, 242, 0.14);
    color: var(--primary-color, #18bcf2);
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }
  .title {
    font-size: 16px;
    font-weight: 600;
    line-height: 1.25;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .sub {
    font-size: 12px;
    color: var(--secondary-text-color);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .pill {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 3px 9px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 600;
    background: var(--secondary-background-color, rgba(127, 127, 127, 0.12));
    color: var(--primary-text-color);
    white-space: nowrap;
  }
  .pill.ok {
    background: rgba(67, 160, 71, 0.16);
    color: var(--success-color, #43a047);
  }
  .pill.warn {
    background: rgba(255, 166, 0, 0.18);
    color: var(--warning-color, #e69500);
  }
  .pill.err {
    background: rgba(219, 68, 55, 0.16);
    color: var(--error-color, #db4437);
  }
  .pill.info {
    background: rgba(24, 188, 242, 0.16);
    color: var(--primary-color, #18bcf2);
  }
  .dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    display: inline-block;
    background: currentColor;
  }
  .kpi-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(110px, 1fr));
    gap: 8px;
    margin-bottom: 12px;
  }
  .kpi {
    padding: 9px 11px;
    border-radius: 10px;
    background: var(--secondary-background-color, rgba(127, 127, 127, 0.08));
  }
  .kpi-label {
    font-size: 11px;
    color: var(--secondary-text-color);
    margin-bottom: 2px;
  }
  .kpi-val {
    font-size: 15px;
    font-weight: 600;
  }
  .kpi-sub {
    font-size: 11px;
    color: var(--secondary-text-color);
    margin-top: 2px;
  }
  .sec-label {
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--secondary-text-color);
    margin: 12px 0 6px;
  }
  .bar-track {
    width: 100%;
    height: 5px;
    border-radius: 999px;
    background: rgba(127, 127, 127, 0.2);
    overflow: hidden;
    margin-top: 4px;
  }
  .bar-fill {
    height: 100%;
    border-radius: 999px;
    transition: width 0.25s ease;
  }
  .alert {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 11px;
    border-radius: 9px;
    font-size: 12px;
    margin-bottom: 12px;
    background: rgba(255, 166, 0, 0.15);
    color: var(--primary-text-color);
    border-left: 3px solid var(--warning-color, #ffa600);
  }
  .empty {
    padding: 18px 8px;
    text-align: center;
    font-size: 13px;
    color: var(--secondary-text-color);
  }
`;

/* ==========================================================================
 * 1. ARUBA CLUSTER CARD (custom:aruba-cluster-card)
 * ========================================================================== */
class ArubaClusterCard extends HTMLElement {
  static getConfigElement() {
    return document.createElement("aruba-cluster-card-editor");
  }

  static getStubConfig(hass) {
    const { hubs } = discoverArubaTopology(hass);
    return {
      hub_device_id: hubs[0]?.device_id || "",
      show_ssids: true,
      show_aps: true,
      allow_more_info: true,
    };
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._lastSig = "";
    this._unsubI18n = null;
  }

  connectedCallback() {
    if (!this._unsubI18n) {
      this._unsubI18n = onI18nLoaded(() => {
        this._lastSig = "";
        this._render();
      });
    }
    if (this._hass) {
      this._render();
    }
  }

  disconnectedCallback() {
    if (this._unsubI18n) {
      this._unsubI18n();
      this._unsubI18n = null;
    }
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    this._config = {
      show_ssids: true,
      show_aps: true,
      allow_more_info: true,
      ...config,
    };
    this._lastSig = "";
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    return 5;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  _render() {
    if (!this._hass || !this.shadowRoot) return;
    const { hubs, aps } = discoverArubaTopology(this._hass);
    const hasExplicitHub = Boolean(this._config.hub_device_id);
    const hub = hasExplicitHub
      ? hubs.find((h) => h.device_id === this._config.hub_device_id) || null
      : hubs[0] || null;

    if (!hub) {
      const emptySig = `empty:${i18nSig(this._hass)}`;
      if (this._lastSig === emptySig) return;
      this._lastSig = emptySig;
      this.shadowRoot.innerHTML = `<style>${SHARED_STYLES}</style><ha-card><div class="empty">${esc(tr(this._hass, "no_hub_found"))}</div></ha-card>`;
      return;
    }

    const states = this._hass.states;
    const clusterAps = aps.filter(
      (a) => !a.hub_device_id || a.hub_device_id === hub.device_id
    );
    const onlineCount = clusterAps.filter((a) => a.online).length;
    const totalClients = numState(states[hub.total_clients_eid], 0) ?? 0;
    const masterAp = isValidState(states[hub.master_ap_eid])
      ? states[hub.master_ap_eid].state
      : null;
    const tpIn = numState(states[hub.throughput_in_eid], 2);
    const tpOut = numState(states[hub.throughput_out_eid], 2);
    const fwVer =
      (isValidState(states[hub.firmware_eid]) && states[hub.firmware_eid].state) ||
      hub.sw_version ||
      null;
    const updOn = hub.update_eid && states[hub.update_eid]?.state === "on";

    const sig = JSON.stringify([
      this._config,
      i18nSig(this._hass),
      totalClients,
      masterAp,
      tpIn,
      tpOut,
      fwVer,
      updOn,
      hub.ssids,
      clusterAps,
    ]);
    if (sig === this._lastSig) return;
    this._lastSig = sig;

    const title = this._config.title || hub.name || tr(this._hass, "cluster_card_default");
    const subParts = [];
    if (masterAp) subParts.push(`${tr(this._hass, "conductor")}: ${masterAp}`);
    if (fwVer) subParts.push(`v${fwVer}`);

    const ssidsHtml =
      this._config.show_ssids !== false && hub.ssids.length > 0
        ? `
          <div class="sec-label">${esc(tr(this._hass, "ssids"))}</div>
          <div class="chips">
            ${hub.ssids
              .map(
                (s) => `
                <span class="chip ${s.active ? "" : "muted"}">
                  <span class="dot" style="color:${s.active ? "var(--success-color,#43a047)" : "var(--secondary-text-color)"}"></span>
                  <span>${esc(s.name)}</span>
                  <strong>${esc(s.clients)}</strong>
                </span>`
              )
              .join("")}
          </div>`
        : "";

    const apsHtml =
      this._config.show_aps !== false && clusterAps.length > 0
        ? `
          <div class="sec-label">${esc(tr(this._hass, "access_points"))} (${onlineCount}/${clusterAps.length})</div>
          <div class="ap-list">
            ${clusterAps
              .map((ap) => {
                const rSummary = ap.radios
                  .filter((r) => r.channel)
                  .map((r) => `${r.band.replace(" GHz", "G")} ${r.channel}${r.util !== null ? ` (${r.util}%)` : ""}`)
                  .join(" · ");
                return `
                  <div class="ap-row ${this._config.allow_more_info !== false ? "clickable" : ""}" data-eid="${esc(ap.primary_entity_id || "")}">
                    <div class="ap-main">
                      <span class="dot" style="color:${ap.online ? "var(--success-color,#43a047)" : "var(--error-color,#db4437)"}"></span>
                      <div class="ap-text">
                        <div class="ap-name">
                          ${esc(ap.name)}
                          ${ap.is_conductor ? `<span class="pill info">${esc(tr(this._hass, "conductor"))}</span>` : ""}
                        </div>
                        <div class="ap-meta">${esc([ap.ip, rSummary].filter(Boolean).join(" · "))}</div>
                      </div>
                    </div>
                    <div class="ap-badges">
                      ${
                        ap.uplink_mbps !== null
                          ? `<span class="pill ${ap.uplink_degraded ? "warn" : "ok"}">${esc(formatSpeedShort(ap.uplink_mbps))}</span>`
                          : ""
                      }
                      ${ap.cpu !== null ? `<span class="pill">${esc(ap.cpu)}% CPU</span>` : ""}
                      <span class="pill"><ha-icon icon="mdi:account-multiple-outline" style="--mdc-icon-size:13px"></ha-icon>${esc(ap.clients ?? 0)}</span>
                    </div>
                  </div>`;
              })
              .join("")}
          </div>`
        : "";

    this.shadowRoot.innerHTML = `
      <style>
        ${SHARED_STYLES}
        .chips {
          display: flex;
          flex-wrap: wrap;
          gap: 6px;
        }
        .chip {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          padding: 5px 10px;
          border-radius: 999px;
          font-size: 12px;
          background: var(--secondary-background-color, rgba(127, 127, 127, 0.1));
        }
        .chip.muted {
          opacity: 0.55;
        }
        .ap-list {
          display: flex;
          flex-direction: column;
          gap: 6px;
        }
        .ap-row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          padding: 8px 10px;
          border-radius: 10px;
          background: var(--secondary-background-color, rgba(127, 127, 127, 0.07));
        }
        .ap-row.clickable {
          cursor: pointer;
        }
        .ap-row.clickable:hover {
          background: rgba(24, 188, 242, 0.09);
        }
        .ap-main {
          display: flex;
          align-items: center;
          gap: 9px;
          min-width: 0;
        }
        .ap-text {
          min-width: 0;
        }
        .ap-name {
          display: flex;
          align-items: center;
          gap: 6px;
          font-size: 13px;
          font-weight: 600;
        }
        .ap-meta {
          font-size: 11px;
          color: var(--secondary-text-color);
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }
        .ap-badges {
          display: flex;
          align-items: center;
          gap: 5px;
          flex-shrink: 0;
        }
      </style>
      <ha-card>
        <div class="hdr">
          <div class="hdr-left">
            <div class="icon-wrap"><ha-icon icon="mdi:access-point-network"></ha-icon></div>
            <div style="min-width:0">
              <div class="title">${esc(title)}</div>
              <div class="sub">${esc(subParts.join(" · "))}</div>
            </div>
          </div>
          <div style="display:flex;align-items:center;gap:6px">
            ${updOn ? `<span class="pill warn">${esc(tr(this._hass, "update_available"))}</span>` : ""}
            <span class="pill ok">${onlineCount}/${clusterAps.length} AP</span>
          </div>
        </div>

        <div class="kpi-grid">
          <div class="kpi">
            <div class="kpi-label">${esc(tr(this._hass, "clients"))}</div>
            <div class="kpi-val">${esc(totalClients)}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">↓ ${esc(tr(this._hass, "throughput_in"))}</div>
            <div class="kpi-val">${tpIn !== null ? `${esc(tpIn)} Mbit/s` : "—"}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">↑ ${esc(tr(this._hass, "throughput_out"))}</div>
            <div class="kpi-val">${tpOut !== null ? `${esc(tpOut)} Mbit/s` : "—"}</div>
          </div>
        </div>

        ${ssidsHtml}
        ${apsHtml}
      </ha-card>
    `;

    if (this._config.allow_more_info !== false) {
      this.shadowRoot.querySelectorAll(".ap-row[data-eid]").forEach((row) => {
        row.addEventListener("click", () => {
          const eid = row.getAttribute("data-eid");
          if (eid) fireMoreInfo(this, eid);
        });
      });
    }
  }
}

/* ==========================================================================
 * 2. ARUBA ACCESS POINT CARD (custom:aruba-ap-card) — Strictly Read-Only!
 * ========================================================================== */
class ArubaApCard extends HTMLElement {
  static getConfigElement() {
    return document.createElement("aruba-ap-card-editor");
  }

  static getStubConfig(hass) {
    const { aps } = discoverArubaTopology(hass);
    return {
      ap_device_id: aps[0]?.device_id || "",
      compact: false,
      allow_more_info: true,
    };
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._lastSig = "";
    this._unsubI18n = null;
  }

  connectedCallback() {
    if (!this._unsubI18n) {
      this._unsubI18n = onI18nLoaded(() => {
        this._lastSig = "";
        this._render();
      });
    }
    if (this._hass) {
      this._render();
    }
  }

  disconnectedCallback() {
    if (this._unsubI18n) {
      this._unsubI18n();
      this._unsubI18n = null;
    }
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    this._config = { compact: false, allow_more_info: true, ...config };
    this._lastSig = "";
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    return this._config.compact ? 3 : 4;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  _render() {
    if (!this._hass || !this.shadowRoot) return;
    const { aps } = discoverArubaTopology(this._hass);
    const hasExplicitAp = Boolean(
      this._config.ap_device_id || this._config.ap_entity || this._config.ap_name
    );
    const ap = hasExplicitAp
      ? aps.find(
          (a) =>
            (this._config.ap_device_id && a.device_id === this._config.ap_device_id) ||
            (this._config.ap_entity && a.primary_entity_id === this._config.ap_entity) ||
            (this._config.ap_name &&
              a.name.toLowerCase() === String(this._config.ap_name).toLowerCase())
        ) || null
      : aps[0] || null;

    if (!ap) {
      const emptySig = `empty:${i18nSig(this._hass)}`;
      if (this._lastSig === emptySig) return;
      this._lastSig = emptySig;
      this.shadowRoot.innerHTML = `<style>${SHARED_STYLES}</style><ha-card><div class="empty">${esc(tr(this._hass, "no_ap_found"))}</div></ha-card>`;
      return;
    }

    const uptimeStr = formatUptimeFromIso(ap.uptime_iso, this._hass);
    const sig = JSON.stringify([this._config, i18nSig(this._hass), ap, uptimeStr]);
    if (sig === this._lastSig) return;
    this._lastSig = sig;

    const title = this._config.title || `Aruba ${ap.name}`;
    const subParts = [ap.model, ap.ip, uptimeStr ? `${tr(this._hass, "uptime")}: ${uptimeStr}` : null].filter(Boolean);

    const radiosHtml =
      ap.radios.length > 0
        ? `
          <div class="radio-table">
            ${ap.radios
              .map(
                (r) => `
                <div class="radio-row">
                  <div class="r-band">${esc(r.band)}</div>
                  <div class="r-ch">${esc(tr(this._hass, "channel"))} <strong>${esc(r.channel || "—")}</strong></div>
                  <div class="r-bar-col">
                    <div style="display:flex;justify-content:space-between;font-size:11px">
                      <span>${esc(tr(this._hass, "utilization"))}</span>
                      <strong>${r.util !== null ? `${esc(r.util)}%` : "—"}</strong>
                    </div>
                    <div class="bar-track">
                      <div class="bar-fill" style="width:${Math.min(100, Math.max(0, r.util ?? 0))}%;background:${utilColor(r.util)}"></div>
                    </div>
                  </div>
                  <div class="r-rf">
                    <span>${esc(tr(this._hass, "tx_power"))}: <strong>${r.tx_dbm !== null ? `${esc(r.tx_dbm)} dBm` : "—"}</strong></span>
                    <span>${esc(tr(this._hass, "noise_floor"))}: <strong>${r.noise_dbm !== null ? `${esc(r.noise_dbm)} dBm` : "—"}</strong></span>
                  </div>
                </div>`
              )
              .join("")}
          </div>`
        : "";

    const footerParts = [];
    if (ap.tp_in_mbps !== null || ap.tp_out_mbps !== null) {
      footerParts.push(`↓ ${ap.tp_in_mbps ?? 0} / ↑ ${ap.tp_out_mbps ?? 0} Mbit/s`);
    }
    if (ap.rx_gb !== null || ap.tx_gb !== null) {
      footerParts.push(`RX ${ap.rx_gb ?? 0} GB · TX ${ap.tx_gb ?? 0} GB`);
    }
    if (ap.interfering_aps !== null) {
      footerParts.push(
        `${tr(this._hass, "interfering")}: ${ap.interfering_aps}${
          ap.rogue_aps ? ` (${tr(this._hass, "rogue")}: ${ap.rogue_aps})` : ""
        }`
      );
    }

    this.shadowRoot.innerHTML = `
      <style>
        ${SHARED_STYLES}
        .hdr.clickable {
          cursor: pointer;
        }
        .radio-table {
          display: flex;
          flex-direction: column;
          gap: 7px;
          margin-top: 4px;
        }
        .radio-row {
          display: grid;
          grid-template-columns: 62px 78px 1fr auto;
          align-items: center;
          gap: 10px;
          padding: 8px 10px;
          border-radius: 10px;
          background: var(--secondary-background-color, rgba(127, 127, 127, 0.07));
          font-size: 12px;
        }
        .r-band {
          font-weight: 700;
        }
        .r-rf {
          display: flex;
          flex-direction: column;
          align-items: flex-end;
          font-size: 11px;
          color: var(--secondary-text-color);
          gap: 2px;
        }
        .r-rf strong {
          color: var(--primary-text-color);
        }
        .foot {
          margin-top: 10px;
          font-size: 11px;
          color: var(--secondary-text-color);
          display: flex;
          flex-wrap: wrap;
          justify-content: space-between;
          gap: 6px;
        }
        @media (max-width: 480px) {
          .radio-row {
            grid-template-columns: 58px 1fr;
          }
          .r-bar-col, .r-rf {
            grid-column: 1 / -1;
            align-items: flex-start;
          }
        }
      </style>
      <ha-card>
        <div class="hdr ${this._config.allow_more_info !== false ? "clickable" : ""}" id="ap-hdr">
          <div class="hdr-left">
            <div class="icon-wrap"><ha-icon icon="mdi:access-point"></ha-icon></div>
            <div style="min-width:0">
              <div class="title">${esc(title)}</div>
              <div class="sub">${esc(subParts.join(" · "))}</div>
            </div>
          </div>
          <div style="display:flex;align-items:center;gap:6px">
            ${ap.is_conductor ? `<span class="pill info">${esc(tr(this._hass, "conductor"))}</span>` : ""}
            <span class="pill ${ap.online ? "ok" : "err"}">
              <span class="dot"></span>
              ${esc(tr(this._hass, ap.online ? "online" : "offline"))}
            </span>
          </div>
        </div>

        ${
          ap.uplink_degraded
            ? `<div class="alert">
                 <ha-icon icon="mdi:cable-data" style="--mdc-icon-size:18px;color:var(--warning-color,#ffa600)"></ha-icon>
                 <span>${esc(tr(this._hass, "degraded_uplink"))}: <strong>${esc(ap.uplink_mbps ?? "—")} Mbit/s (${esc(ap.uplink_duplex || "—")})</strong></span>
               </div>`
            : ""
        }

        <div class="kpi-grid">
          <div class="kpi">
            <div class="kpi-label">${esc(tr(this._hass, "clients"))}</div>
            <div class="kpi-val">${esc(ap.clients ?? "—")}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">${esc(tr(this._hass, "cpu"))}</div>
            <div class="kpi-val">${ap.cpu !== null ? `${esc(ap.cpu)}%` : "—"}</div>
            ${
              ap.cpu !== null
                ? `<div class="bar-track"><div class="bar-fill" style="width:${Math.min(100, ap.cpu)}%;background:${utilColor(ap.cpu)}"></div></div>`
                : ""
            }
          </div>
          <div class="kpi">
            <div class="kpi-label">${esc(tr(this._hass, "ram_free"))}</div>
            <div class="kpi-val">${ap.mem_mb !== null ? `${esc(ap.mem_mb)} MB` : "—"}</div>
          </div>
          <div class="kpi">
            <div class="kpi-label">${esc(tr(this._hass, "uplink"))}</div>
            <div class="kpi-val">${ap.uplink_mbps !== null ? `${esc(ap.uplink_mbps)} Mbit/s` : "—"}</div>
            <div class="kpi-sub">${esc([ap.uplink_port, ap.uplink_duplex, ap.rx_crc_errors ? `CRC: ${ap.rx_crc_errors}` : null].filter(Boolean).join(" · "))}</div>
          </div>
        </div>

        ${this._config.compact ? "" : radiosHtml}
        ${!this._config.compact && footerParts.length > 0 ? `<div class="foot"><span>${esc(footerParts.join("  •  "))}</span></div>` : ""}
      </ha-card>
    `;

    if (this._config.allow_more_info !== false && ap.primary_entity_id) {
      this.shadowRoot.getElementById("ap-hdr")?.addEventListener("click", () => {
        fireMoreInfo(this, ap.primary_entity_id);
      });
    }
  }
}

/* ==========================================================================
 * 3. ARUBA GUEST WI-FI QR KIOSK CARD (custom:aruba-guest-qr-card)
 *    100% Inert Wall-Tablet Kiosk Mode: Zero toggles, Zero buttons, Zero popups!
 * ========================================================================== */
class ArubaGuestQrCard extends HTMLElement {
  static getConfigElement() {
    return document.createElement("aruba-guest-qr-card-editor");
  }

  static getStubConfig(hass) {
    const { qrBundles } = discoverArubaTopology(hass);
    return {
      entity: qrBundles[0]?.qr_entity_id || "",
      show_clients: false,
      show_password_chip: true,
    };
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._lastSig = "";
    this._unsubI18n = null;
  }

  connectedCallback() {
    if (!this._unsubI18n) {
      this._unsubI18n = onI18nLoaded(() => {
        this._lastSig = "";
        this._render();
      });
    }
    if (this._hass) {
      this._render();
    }
  }

  disconnectedCallback() {
    if (this._unsubI18n) {
      this._unsubI18n();
      this._unsubI18n = null;
    }
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    this._config = {
      show_clients: false,
      show_password_chip: true,
      ...config,
    };
    this._lastSig = "";
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    return 5;
  }

  getGridOptions() {
    return { columns: 6, min_columns: 6 };
  }

  _render() {
    if (!this._hass || !this.shadowRoot) return;
    const { qrBundles } = discoverArubaTopology(this._hass);
    const hasExplicitEntity = Boolean(this._config.entity);
    const bundle = hasExplicitEntity
      ? qrBundles.find((b) => b.qr_entity_id === this._config.entity) || null
      : qrBundles[0] || null;

    const qrEid = hasExplicitEntity ? this._config.entity : bundle?.qr_entity_id || null;
    const st = qrEid ? this._hass.states[qrEid] : null;
    if (!st) {
      const emptySig = `empty:${i18nSig(this._hass)}`;
      if (this._lastSig === emptySig) return;
      this._lastSig = emptySig;
      this.shadowRoot.innerHTML = `<style>${SHARED_STYLES}</style><ha-card><div class="empty">${esc(tr(this._hass, "no_qr_found"))}</div></ha-card>`;
      return;
    }

    const swSt = bundle?.switch_entity_id ? this._hass.states[bundle.switch_entity_id] : null;
    const switchAllows = swSt ? swSt.state === "on" : true;
    const active = switchAllows && isValidState(st);
    const rawPic = String(st.attributes?.entity_picture || "");
    const safePic = active && rawPic.startsWith("/api/image_proxy/") ? rawPic : "";
    const essid =
      st.attributes?.essid ||
      swSt?.attributes?.essid ||
      bundle?.essid ||
      tr(this._hass, "guest_qr_default");
    const password = active ? st.attributes?.password || null : null;
    const guestCount =
      this._config.show_clients && bundle?.clients_entity_id
        ? numState(this._hass.states[bundle.clients_entity_id], 0)
        : null;

    const sig = JSON.stringify([
      this._config,
      i18nSig(this._hass),
      active,
      safePic,
      essid,
      password,
      guestCount,
    ]);
    if (sig === this._lastSig) return;
    this._lastSig = sig;

    const title = this._config.title || tr(this._hass, "guest_qr_default");
    const subtitle = this._config.subtitle || tr(this._hass, "scan_to_connect");

    this.shadowRoot.innerHTML = `
      <style>
        ${SHARED_STYLES}
        ha-card {
          text-align: center;
          user-select: none;
        }
        .kiosk-wrap {
          display: flex;
          flex-direction: column;
          align-items: center;
          gap: 10px;
          padding: 4px 0;
        }
        .ssid-badge {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          padding: 5px 14px;
          border-radius: 999px;
          font-size: 14px;
          font-weight: 600;
          background: rgba(24, 188, 242, 0.14);
          color: var(--primary-color, #18bcf2);
        }
        .qr-frame {
          background: #ffffff;
          padding: 12px;
          border-radius: 16px;
          box-shadow: 0 2px 10px rgba(0, 0, 0, 0.08);
          display: inline-flex;
          align-items: center;
          justify-content: center;
          max-width: 260px;
        }
        .qr-frame img {
          display: block;
          width: 100%;
          max-width: 236px;
          height: auto;
          pointer-events: none;
        }
        .pw-box {
          padding: 6px 14px;
          border-radius: 10px;
          background: var(--secondary-background-color, rgba(127, 127, 127, 0.1));
          font-size: 13px;
          user-select: text;
        }
        .pw-box code {
          font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
          font-weight: 700;
          font-size: 14px;
        }
        .off-box {
          padding: 26px 12px;
          display: flex;
          flex-direction: column;
          align-items: center;
          gap: 8px;
          color: var(--secondary-text-color);
        }
      </style>
      <ha-card>
        <div class="kiosk-wrap">
          <div class="title" style="font-size:18px">${esc(title)}</div>
          ${
            active && safePic
              ? `
                <div class="ssid-badge">
                  <ha-icon icon="mdi:wifi" style="--mdc-icon-size:17px"></ha-icon>
                  <span>${esc(essid)}</span>
                  ${guestCount !== null ? `<span class="pill" style="margin-left:4px">${esc(guestCount)}</span>` : ""}
                </div>
                <div class="qr-frame">
                  <img src="${esc(safePic)}" alt="${esc(essid)} QR" draggable="false" />
                </div>
                <div class="sub" style="white-space:normal">${esc(subtitle)}</div>
                ${
                  password && this._config.show_password_chip !== false
                    ? `<div class="pw-box">${esc(tr(this._hass, "password_label"))}: <code>${esc(password)}</code></div>`
                    : ""
                }
              `
              : `
                <div class="off-box">
                  <ha-icon icon="mdi:wifi-off" style="--mdc-icon-size:40px;opacity:0.55"></ha-icon>
                  <div style="font-weight:600;color:var(--primary-text-color)">${esc(tr(this._hass, "guest_off_title"))}</div>
                  <div class="sub" style="white-space:normal">${esc(tr(this._hass, "guest_off_sub"))}</div>
                </div>
              `
          }
        </div>
      </ha-card>
    `;
  }
}

/* ==========================================================================
 * 4. ARUBA GUEST WI-FI CONTROL CARD (custom:aruba-guest-control-card)
 *    Admin card with persistent <input> DOM so 15s polling never steals focus!
 * ========================================================================== */
class ArubaGuestControlCard extends HTMLElement {
  static getConfigElement() {
    return document.createElement("aruba-guest-control-card-editor");
  }

  static getStubConfig(hass) {
    const { qrBundles } = discoverArubaTopology(hass);
    return {
      qr_entity: qrBundles[0]?.qr_entity_id || "",
      show_qr_preview: true,
    };
  }

  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = { show_qr_preview: true, show_guest_list: true, allow_non_guest: false };
    this._hass = null;
    this._skeletonBuilt = false;
    this._confirmingRotate = false;
    this._confirmTimer = null;
    this._busy = false;
    this._revealInput = false;
    this._feedback = null;
    this._lastMainSig = "";
    this._lastRotateSig = "";
    this._lastGuestSig = null;
    this._unsubI18n = null;
  }

  connectedCallback() {
    if (!this._unsubI18n) {
      this._unsubI18n = onI18nLoaded(() => {
        this._lastMainSig = "";
        this._lastRotateSig = "";
        this._lastGuestSig = null;
        this._updateView();
      });
    }
    if (this._hass) {
      this._updateView();
    }
  }

  disconnectedCallback() {
    if (this._unsubI18n) {
      this._unsubI18n();
      this._unsubI18n = null;
    }
    if (this._confirmTimer) {
      clearTimeout(this._confirmTimer);
      this._confirmTimer = null;
    }
    this._confirmingRotate = false;
  }

  setConfig(config) {
    if (!config) throw new Error("Invalid configuration");
    this._config = { show_qr_preview: true, show_guest_list: true, allow_non_guest: false, ...config };
    this._lastMainSig = "";
    this._lastRotateSig = "";
    this._lastGuestSig = null;
    this._updateView();
  }

  set hass(hass) {
    this._hass = hass;
    this._updateView();
  }

  getCardSize() {
    return 4;
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6 };
  }

  _resolveBundle() {
    const { qrBundles } = discoverArubaTopology(this._hass);
    const targetQr = this._config.qr_entity || this._config.entity || "";
    const hasExplicitTarget = Boolean(targetQr || this._config.ssid);
    if (hasExplicitTarget) {
      return (
        qrBundles.find(
          (b) =>
            (targetQr && b.qr_entity_id === targetQr) ||
            (this._config.ssid &&
              (b.essid === this._config.ssid || b.profile_name === this._config.ssid))
        ) || null
      );
    }
    return qrBundles[0] || null;
  }

  _ensureSkeleton() {
    if (this._skeletonBuilt || !this.shadowRoot) return;
    this._skeletonBuilt = true;
    this.shadowRoot.innerHTML = `
      <style>
        ${SHARED_STYLES}
        .top-Area { margin-bottom: 10px; }
        .ctrl-row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 10px;
          padding: 10px 12px;
          border-radius: 10px;
          background: var(--secondary-background-color, rgba(127, 127, 127, 0.08));
          margin-bottom: 10px;
        }
        .preview-row {
          display: flex;
          align-items: center;
          gap: 12px;
          margin-bottom: 10px;
        }
        .mini-qr {
          background: #fff;
          padding: 6px;
          border-radius: 10px;
          width: 84px;
          height: 84px;
          flex-shrink: 0;
          display: flex;
          align-items: center;
          justify-content: center;
        }
        .mini-qr img {
          width: 100%;
          height: 100%;
          object-fit: contain;
        }
        .btn {
          border: none;
          border-radius: 9px;
          padding: 8px 13px;
          font-size: 12px;
          font-weight: 600;
          cursor: pointer;
          display: inline-flex;
          align-items: center;
          justify-content: center;
          gap: 6px;
          background: rgba(24, 188, 242, 0.16);
          color: var(--primary-color, #18bcf2);
        }
        .btn.primary {
          background: var(--primary-color, #18bcf2);
          color: #fff;
        }
        .btn.warn {
          background: var(--warning-color, #ffa600);
          color: #fff;
        }
        .btn:disabled {
          opacity: 0.45;
          cursor: not-allowed;
        }
        .pw-form {
          display: flex;
          gap: 6px;
          margin-top: 8px;
        }
        .pw-input-wrap {
          position: relative;
          flex: 1;
          display: flex;
          align-items: center;
        }
        .pw-input {
          width: 100%;
          box-sizing: border-box;
          padding: 8px 34px 8px 11px;
          border-radius: 9px;
          border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.3));
          background: var(--card-background-color, transparent);
          color: var(--primary-text-color);
          font-size: 13px;
        }
        .eye-btn {
          position: absolute;
          right: 6px;
          background: none;
          border: none;
          color: var(--secondary-text-color);
          cursor: pointer;
          padding: 4px;
          display: flex;
        }
        .toggle-btn {
          min-width: 74px;
        }
        .chip-btn {
          padding: 5px 10px;
          font-size: 11px;
          border-radius: 999px;
        }
        .msg {
          margin-top: 8px;
          padding: 7px 10px;
          border-radius: 8px;
          font-size: 12px;
        }
        .msg.ok {
          background: rgba(67, 160, 71, 0.16);
          color: var(--success-color, #43a047);
        }
        .msg.err {
          background: rgba(219, 68, 55, 0.16);
          color: var(--error-color, #db4437);
        }
        .g-sec {
          margin-top: 12px;
          padding-top: 10px;
          border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.22));
        }
        .g-hdr {
          font-size: 11px;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.04em;
          color: var(--secondary-text-color);
          margin-bottom: 6px;
          display: flex;
          justify-content: space-between;
        }
        .g-list { display: flex; flex-direction: column; gap: 6px; }
        .g-row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          padding: 7px 9px;
          border-radius: 10px;
          background: var(--secondary-background-color, rgba(127, 127, 127, 0.08));
        }
        .g-main { min-width: 0; flex: 1; }
        .g-name { font-size: 13px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
        .g-meta { font-size: 11px; color: var(--secondary-text-color); margin-top: 2px; }
      </style>
      <ha-card>
        <div id="slot-main"></div>
        <div id="slot-controls">
          <div style="display:flex;flex-wrap:wrap;gap:6px" id="slot-rotate"></div>
          <form class="pw-form" id="pw-form">
            <div class="pw-input-wrap">
              <input class="pw-input" id="pw-input" type="password" minlength="8" maxlength="63" autocomplete="off" />
              <button class="eye-btn" id="eye-btn" type="button" aria-label="Toggle visibility">
                <ha-icon id="eye-icon" icon="mdi:eye-outline" style="--mdc-icon-size:17px"></ha-icon>
              </button>
            </div>
            <button class="btn primary" id="pw-save" type="submit"></button>
          </form>
        </div>
        <div id="slot-guests"></div>
        <div id="slot-feedback"></div>
      </ha-card>
    `;

    const eyeBtn = this.shadowRoot.getElementById("eye-btn");
    const pwInput = this.shadowRoot.getElementById("pw-input");
    const eyeIcon = this.shadowRoot.getElementById("eye-icon");
    eyeBtn?.addEventListener("click", () => {
      this._revealInput = !this._revealInput;
      if (pwInput) pwInput.type = this._revealInput ? "text" : "password";
      if (eyeIcon) eyeIcon.setAttribute("icon", this._revealInput ? "mdi:eye-off-outline" : "mdi:eye-outline");
    });

    this.shadowRoot.getElementById("pw-form")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      await this._handleSaveCustomPassword();
    });
  }

  _setFeedback(kind, text) {
    this._feedback = text ? { kind, text } : null;
    this._renderFeedback();
  }

  _renderGuestList(guestsSlot, bundle) {
    if (this._config.show_guest_list === false || !this._hass) {
      guestsSlot.innerHTML = "";
      return;
    }
    const states = this._hass.states || {};
    const entitiesReg = this._hass.entities || {};
    let guestSensor = null;
    if (bundle?.hub_device_id) {
      const regMatch = Object.entries(entitiesReg).find(
        ([eid, reg]) =>
          reg &&
          reg.platform === DOMAIN &&
          reg.translation_key === "cluster_guests_present" &&
          reg.device_id === bundle.hub_device_id &&
          states[eid]
      );
      if (regMatch) {
        guestSensor = states[regMatch[0]];
      }
    }
    if (!guestSensor) {
      const hasHubRegistry = Object.values(entitiesReg).some(
        (reg) => reg && reg.platform === DOMAIN && reg.translation_key === "cluster_guests_present"
      );
      if (!bundle?.hub_device_id || !hasHubRegistry) {
        guestSensor = Object.entries(states).find(
          ([eid]) => eid.startsWith("binary_sensor.aruba_") && eid.endsWith("_guests_present")
        )?.[1];
      }
    }
    const targetEssid = String(bundle?.essid || "").trim().toLowerCase();
    const matchBundle = (g) =>
      !targetEssid || !g?.essid || String(g.essid).trim().toLowerCase() === targetEssid;
    const details = (
      Array.isArray(guestSensor?.attributes?.guest_details)
        ? guestSensor.attributes.guest_details
        : []
    ).filter(matchBundle);
    const excludedDetails = (
      Array.isArray(guestSensor?.attributes?.excluded_guest_details)
        ? guestSensor.attributes.excluded_guest_details
        : []
    ).filter(matchBundle);
    const guestSig = JSON.stringify([
      i18nSig(this._hass),
      this._busy,
      bundle?.config_entry_id || "",
      bundle?.essid || "",
      details,
      excludedDetails,
    ]);
    if (guestSig === this._lastGuestSig) return;
    this._lastGuestSig = guestSig;

    guestsSlot.innerHTML = `
      <div class="g-sec">
        <div class="g-hdr">
          <span>${esc(tr(this._hass, "connected_guests_title"))}</span>
          <span>${details.length}</span>
        </div>
        ${
          details.length === 0
            ? `<div class="sub">${esc(tr(this._hass, "no_guests_connected"))}</div>`
            : `<div class="g-list">
                ${details
                  .map(
                    (g) => `
                    <div class="g-row">
                      <div class="g-main">
                        <div class="g-name">${esc(g.name || g.mac)}</div>
                        <div class="g-meta">
                          ${esc(g.ap || "-")}${g.signal != null ? ` · ${g.signal} dB` : ""}${g.randomized_mac ? ` · ${esc(tr(this._hass, "badge_private_mac"))}` : ""}
                        </div>
                      </div>
                      <button class="btn chip-btn" data-excl-mac="${esc(g.mac)}" data-excl-name="${esc(g.name || g.mac)}" type="button" ${this._busy ? "disabled" : ""}>
                        <ha-icon icon="mdi:account-minus-outline" style="--mdc-icon-size:14px"></ha-icon>
                        ${esc(tr(this._hass, "exclude_guest_btn"))}
                      </button>
                    </div>
                  `
                  )
                  .join("")}
              </div>`
        }
        ${
          excludedDetails.length > 0
            ? `
            <div class="g-hdr" style="margin-top:10px;opacity:0.8">
              <span>${esc(tr(this._hass, "excluded_guests_title"))}</span>
              <span>${excludedDetails.length}</span>
            </div>
            <div class="g-list">
              ${excludedDetails
                .map(
                  (g) => `
                  <div class="g-row" style="opacity:0.78">
                    <div class="g-main">
                      <div class="g-name">${esc(g.name || g.mac)}</div>
                      <div class="g-meta">
                        ${esc(g.ap || "-")}${g.signal != null ? ` · ${g.signal} dB` : ""}${g.randomized_mac ? ` · ${esc(tr(this._hass, "badge_private_mac"))}` : ""}
                      </div>
                    </div>
                    <button class="btn chip-btn" data-rest-mac="${esc(g.mac)}" data-rest-name="${esc(g.name || g.mac)}" type="button" ${this._busy ? "disabled" : ""}>
                      <ha-icon icon="mdi:account-plus-outline" style="--mdc-icon-size:14px"></ha-icon>
                      ${esc(tr(this._hass, "restore_guest_btn"))}
                    </button>
                  </div>
                `
                )
                .join("")}
            </div>
          `
            : ""
        }
      </div>
    `;

    const handleToggleExclude = async (mac, name, remove) => {
      if (!mac || this._busy) return;
      this._busy = true;
      this._setFeedback(null, "");
      try {
        const payload = { mac, ...(remove ? { remove: true } : {}) };
        if (bundle?.config_entry_id) payload.config_entry_id = bundle.config_entry_id;
        await this._hass.callService(DOMAIN, "exclude_guest_presence_mac", payload);
        this._setFeedback(
          "ok",
          `${tr(this._hass, remove ? "guest_restored_ok" : "guest_excluded_ok")} ${name}`
        );
      } catch (err) {
        this._setFeedback("err", err?.message || String(err));
      } finally {
        this._busy = false;
        this._lastGuestSig = null;
        this._updateView();
      }
    };

    guestsSlot.querySelectorAll("button[data-excl-mac]").forEach((btn) => {
      btn.addEventListener("click", () =>
        handleToggleExclude(
          btn.getAttribute("data-excl-mac"),
          btn.getAttribute("data-excl-name") || btn.getAttribute("data-excl-mac"),
          false
        )
      );
    });
    guestsSlot.querySelectorAll("button[data-rest-mac]").forEach((btn) => {
      btn.addEventListener("click", () =>
        handleToggleExclude(
          btn.getAttribute("data-rest-mac"),
          btn.getAttribute("data-rest-name") || btn.getAttribute("data-rest-mac"),
          true
        )
      );
    });
  }

  _renderFeedback() {
    const el = this.shadowRoot?.getElementById("slot-feedback");
    if (!el) return;
    if (!this._feedback) {
      el.innerHTML = "";
      return;
    }
    el.innerHTML = `<div class="msg ${this._feedback.kind === "err" ? "err" : "ok"}">${esc(this._feedback.text)}</div>`;
  }

  async _handleToggleSsid(switchEid, turnOn) {
    if (!this._hass || !switchEid || this._busy) return;
    this._busy = true;
    this._setFeedback(null, "");
    this._updateView();
    try {
      await this._hass.callService("switch", turnOn ? "turn_on" : "turn_off", {
        entity_id: switchEid,
      });
    } catch (err) {
      this._setFeedback("err", err?.message || String(err));
    } finally {
      this._busy = false;
      this._updateView();
    }
  }

  async _handleRotateRandom(bundle) {
    if (!this._hass || !bundle || this._busy) return;
    if (!this._confirmingRotate) {
      this._confirmingRotate = true;
      if (this._confirmTimer) clearTimeout(this._confirmTimer);
      this._confirmTimer = setTimeout(() => {
        this._confirmingRotate = false;
        this._updateView();
      }, 4500);
      this._updateView();
      return;
    }

    if (this._confirmTimer) clearTimeout(this._confirmTimer);
    this._confirmingRotate = false;
    this._busy = true;
    this._updateView();
    try {
      if (bundle.regenerate_button_id && this._hass.states[bundle.regenerate_button_id]) {
        await this._hass.callService("button", "press", {
          entity_id: bundle.regenerate_button_id,
        });
      } else {
        const payload = { ssid: bundle.profile_name || bundle.essid };
        if (bundle.config_entry_id) payload.config_entry_id = bundle.config_entry_id;
        if (this._config.allow_non_guest === true) payload.allow_non_guest = true;
        await this._hass.callService(DOMAIN, "set_ssid_password", payload);
      }
      this._setFeedback("ok", tr(this._hass, "rotated_ok"));
    } catch (err) {
      this._setFeedback("err", err?.message || String(err));
    } finally {
      this._busy = false;
      this._updateView();
    }
  }

  async _handleSaveCustomPassword() {
    const bundle = this._resolveBundle();
    const pwInput = this.shadowRoot?.getElementById("pw-input");
    if (!this._hass || !bundle || !pwInput || this._busy) return;
    const rawPw = pwInput.value;
    const validationErr = validatePassphraseClient(rawPw, this._hass);
    if (validationErr) {
      this._setFeedback("err", validationErr);
      return;
    }

    this._busy = true;
    this._updateView();
    try {
      const payload = {
        ssid: bundle.profile_name || bundle.essid,
        password: rawPw,
      };
      if (bundle.config_entry_id) payload.config_entry_id = bundle.config_entry_id;
      if (this._config.allow_non_guest === true) payload.allow_non_guest = true;
      await this._hass.callService(DOMAIN, "set_ssid_password", payload);
      pwInput.value = "";
      this._setFeedback("ok", tr(this._hass, "pw_saved_ok"));
    } catch (err) {
      this._setFeedback("err", err?.message || String(err));
    } finally {
      this._busy = false;
      this._updateView();
    }
  }

  _updateView() {
    if (!this._hass || !this.shadowRoot) return;
    this._ensureSkeleton();

    const mainSlot = this.shadowRoot.getElementById("slot-main");
    const ctrlWrap = this.shadowRoot.getElementById("slot-controls");
    const rotateSlot = this.shadowRoot.getElementById("slot-rotate");
    const pwInput = this.shadowRoot.getElementById("pw-input");
    const pwSave = this.shadowRoot.getElementById("pw-save");
    const guestsSlot = this.shadowRoot.getElementById("slot-guests");
    if (!mainSlot || !ctrlWrap || !rotateSlot || !pwInput || !pwSave) return;

    const bundle = this._resolveBundle();
    if (guestsSlot) {
      this._renderGuestList(guestsSlot, bundle);
    }
    if (!bundle) {
      const emptySig = `empty:${i18nSig(this._hass)}`;
      if (this._lastMainSig !== emptySig) {
        this._lastMainSig = emptySig;
        mainSlot.innerHTML = `<div class="empty">${esc(tr(this._hass, "no_qr_found"))}</div>`;
      }
      ctrlWrap.style.display = "none";
      return;
    }

    const states = this._hass.states;
    const qrSt = states[bundle.qr_entity_id];
    const swEid = this._config.switch_entity || bundle.switch_entity_id;
    const clEid = this._config.clients_entity || bundle.clients_entity_id;
    const swSt = swEid ? states[swEid] : null;
    const hasWriteControls = Boolean(swSt || bundle.regenerate_button_id);
    const netType =
      swSt?.attributes?.network_type ||
      qrSt?.attributes?.network_type ||
      bundle.network_type ||
      (bundle.regenerate_button_id ? "guest" : null);
    const isGuestNetwork =
      bundle.is_guest || String(netType || "").toLowerCase() === "guest";
    const canRotatePassword =
      hasWriteControls && (isGuestNetwork || this._config.allow_non_guest === true);

    const qrReady = isValidState(qrSt);
    const isBroadcastOn = swSt ? swSt.state === "on" : qrReady;
    const guestClients = clEid ? numState(states[clEid], 0) ?? 0 : 0;
    const rawPic = String(qrSt?.attributes?.entity_picture || "");
    const safePic =
      isBroadcastOn && qrReady && rawPic.startsWith("/api/image_proxy/") ? rawPic : "";
    const curPw = isBroadcastOn && qrReady ? qrSt?.attributes?.password || null : null;
    const title = this._config.title || `${tr(this._hass, "guest_ctrl_default")} (${bundle.essid})`;

    const mainSig = JSON.stringify([
      this._config,
      i18nSig(this._hass),
      this._busy,
      bundle.qr_entity_id,
      bundle.essid,
      swEid,
      Boolean(swSt),
      netType,
      hasWriteControls,
      canRotatePassword,
      isBroadcastOn,
      guestClients,
      safePic,
      curPw,
      title,
    ]);
    if (mainSig !== this._lastMainSig) {
      this._lastMainSig = mainSig;
      mainSlot.innerHTML = `
        <div class="hdr">
          <div class="hdr-left">
            <div class="icon-wrap"><ha-icon icon="mdi:wifi-cog"></ha-icon></div>
            <div style="min-width:0">
              <div class="title">${esc(title)}</div>
              <div class="sub">${esc(bundle.essid)} · ${esc(tr(this._hass, "guests"))}: <strong>${esc(guestClients)}</strong></div>
            </div>
          </div>
          <span class="pill ${isBroadcastOn ? "ok" : "err"}">
            <span class="dot"></span>
            ${esc(tr(this._hass, isBroadcastOn ? "active" : "disabled"))}
          </span>
        </div>

        ${
          swSt
            ? `<div class="ctrl-row">
                 <div>
                   <div style="font-size:13px;font-weight:600">${esc(tr(this._hass, "wifi_status"))}: ${esc(bundle.essid)}</div>
                   <div class="sub">${esc(netType || "guest")}</div>
                 </div>
                 <button class="btn toggle-btn ${isBroadcastOn ? "primary" : ""}" id="toggle-ssid-btn" type="button" ${this._busy ? "disabled" : ""}>
                   ${esc(tr(this._hass, isBroadcastOn ? "toggle_on" : "toggle_off"))}
                 </button>
               </div>`
            : ""
        }

        ${
          this._config.show_qr_preview !== false && safePic
            ? `<div class="preview-row">
                 <div class="mini-qr"><img src="${esc(safePic)}" alt="QR" draggable="false" /></div>
                 <div style="min-width:0;flex:1">
                   <div style="font-size:12px;color:var(--secondary-text-color)">${esc(tr(this._hass, "network_label"))}: <strong style="color:var(--primary-text-color)">${esc(bundle.essid)}</strong></div>
                   ${
                     curPw
                       ? `<div style="margin-top:6px;display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                            <code style="font-size:13px;font-weight:700">${esc(curPw)}</code>
                            <button class="btn" id="copy-pw-btn" type="button" style="padding:4px 9px;font-size:11px">${esc(tr(this._hass, "copy"))}</button>
                          </div>`
                       : ""
                   }
                 </div>
               </div>`
            : ""
        }

        ${!hasWriteControls ? `<div class="alert">${esc(tr(this._hass, "write_controls_hint"))}</div>` : ""}
        ${hasWriteControls && !canRotatePassword ? `<div class="alert">${esc(tr(this._hass, "non_guest_rotation_hint"))}</div>` : ""}
      `;

      mainSlot.querySelector("#toggle-ssid-btn")?.addEventListener("click", () => {
        this._handleToggleSsid(swEid, !isBroadcastOn);
      });
      mainSlot.querySelector("#copy-pw-btn")?.addEventListener("click", async (ev) => {
        if (!curPw || !navigator.clipboard) return;
        try {
          await navigator.clipboard.writeText(curPw);
          ev.currentTarget.textContent = tr(this._hass, "copied");
        } catch (_e) {
          // Clipboard API may be unavailable on insecure HTTP contexts
        }
      });
    }

    ctrlWrap.style.display = canRotatePassword ? "block" : "none";
    if (canRotatePassword) {
      const rotateSig = JSON.stringify([
        i18nSig(this._hass),
        this._confirmingRotate,
        this._busy,
        bundle.qr_entity_id,
      ]);
      if (rotateSig !== this._lastRotateSig) {
        this._lastRotateSig = rotateSig;
        rotateSlot.innerHTML = this._confirmingRotate
          ? `
            <button class="btn warn" id="rot-btn" type="button" ${this._busy ? "disabled" : ""}>
              <ha-icon icon="mdi:check" style="--mdc-icon-size:15px"></ha-icon>
              ${esc(tr(this._hass, "confirm_rotate"))}
            </button>
            <button class="btn" id="rot-cancel" type="button">${esc(tr(this._hass, "cancel"))}</button>
          `
          : `
            <button class="btn" id="rot-btn" type="button" ${this._busy ? "disabled" : ""}>
              <ha-icon icon="mdi:autorenew" style="--mdc-icon-size:15px"></ha-icon>
              ${esc(tr(this._hass, this._busy ? "rotating" : "rotate_random"))}
            </button>
          `;

        rotateSlot.querySelector("#rot-btn")?.addEventListener("click", () => {
          this._handleRotateRandom(this._resolveBundle());
        });
        rotateSlot.querySelector("#rot-cancel")?.addEventListener("click", () => {
          this._confirmingRotate = false;
          this._updateView();
        });
      }

      pwInput.placeholder = tr(this._hass, "custom_pw_placeholder");
      pwInput.disabled = this._busy;
      pwSave.textContent = tr(this._hass, "apply_pw");
      pwSave.disabled = this._busy;
    }
    this._renderFeedback();
  }
}

/* ==========================================================================
 * VISUAL CARD EDITORS FOR LOVELACE UI PICKER
 * ========================================================================== */
const EDITOR_STYLES = `
  .ed-wrap {
    display: flex;
    flex-direction: column;
    gap: 12px;
    padding: 8px 0;
    color: var(--primary-text-color);
  }
  label.field {
    display: flex;
    flex-direction: column;
    gap: 4px;
    font-size: 13px;
    font-weight: 500;
  }
  select, input[type="text"] {
    padding: 8px 10px;
    border-radius: 8px;
    border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.35));
    background: var(--card-background-color, #fff);
    color: var(--primary-text-color);
    font-size: 13px;
  }
  label.chk {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 13px;
    cursor: pointer;
  }
`;

class _BaseArubaCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._renderedOnce = false;
    this._renderedI18nSig = "";
    this._unsubI18n = null;
  }

  connectedCallback() {
    if (!this._unsubI18n) {
      this._unsubI18n = onI18nLoaded(() => {
        if (this._hass) {
          this._render();
          this._renderedOnce = true;
          this._renderedI18nSig = i18nSig(this._hass);
        }
      });
    }
    if (this._hass && this._renderedI18nSig !== i18nSig(this._hass)) {
      this._render();
      this._renderedOnce = true;
      this._renderedI18nSig = i18nSig(this._hass);
    }
  }

  disconnectedCallback() {
    if (this._unsubI18n) {
      this._unsubI18n();
      this._unsubI18n = null;
    }
  }

  setConfig(config) {
    const next = { ...config };
    if (
      this._renderedOnce &&
      JSON.stringify(next) === JSON.stringify(this._config) &&
      (!this._hass || this._renderedI18nSig === i18nSig(this._hass))
    ) {
      return;
    }
    this._config = next;
    this._render();
    if (this._hass) {
      this._renderedOnce = true;
      this._renderedI18nSig = i18nSig(this._hass);
    }
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first || (hass && this._renderedI18nSig !== i18nSig(hass))) {
      this._render();
      this._renderedOnce = true;
      this._renderedI18nSig = i18nSig(hass);
    }
  }

  _update(key, val) {
    const next = { ...this._config };
    if (val === "" || val === undefined) {
      delete next[key];
    } else {
      next[key] = val;
    }
    this._config = next;
    fireConfigChanged(this, next);
  }
}

class ArubaClusterCardEditor extends _BaseArubaCardEditor {
  _render() {
    if (!this._hass || !this.shadowRoot) return;
    const { hubs } = discoverArubaTopology(this._hass);
    this.shadowRoot.innerHTML = `
      <style>${EDITOR_STYLES}</style>
      <div class="ed-wrap">
        <label class="field">
          <span>${esc(tr(this._hass, "ed_hub"))}</span>
          <select id="f-hub">
            <option value="">${esc(tr(this._hass, "ed_auto"))}</option>
            ${hubs
              .map(
                (h) =>
                  `<option value="${esc(h.device_id)}" ${this._config.hub_device_id === h.device_id ? "selected" : ""}>${esc(h.name)}</option>`
              )
              .join("")}
          </select>
        </label>
        <label class="field">
          <span>${esc(tr(this._hass, "ed_title"))}</span>
          <input id="f-title" type="text" value="${esc(this._config.title || "")}" />
        </label>
        <label class="chk">
          <input id="f-ssids" type="checkbox" ${this._config.show_ssids !== false ? "checked" : ""} />
          <span>${esc(tr(this._hass, "ed_show_ssids"))}</span>
        </label>
        <label class="chk">
          <input id="f-aps" type="checkbox" ${this._config.show_aps !== false ? "checked" : ""} />
          <span>${esc(tr(this._hass, "ed_show_aps"))}</span>
        </label>
        <label class="chk">
          <input id="f-more" type="checkbox" ${this._config.allow_more_info !== false ? "checked" : ""} />
          <span>${esc(tr(this._hass, "ed_allow_more_info"))}</span>
        </label>
      </div>
    `;
    this.shadowRoot.getElementById("f-hub")?.addEventListener("change", (e) => this._update("hub_device_id", e.target.value));
    this.shadowRoot.getElementById("f-title")?.addEventListener("input", (e) => this._update("title", e.target.value));
    this.shadowRoot.getElementById("f-ssids")?.addEventListener("change", (e) => this._update("show_ssids", e.target.checked));
    this.shadowRoot.getElementById("f-aps")?.addEventListener("change", (e) => this._update("show_aps", e.target.checked));
    this.shadowRoot.getElementById("f-more")?.addEventListener("change", (e) => this._update("allow_more_info", e.target.checked));
  }
}

class ArubaApCardEditor extends _BaseArubaCardEditor {
  _render() {
    if (!this._hass || !this.shadowRoot) return;
    const { aps } = discoverArubaTopology(this._hass);
    this.shadowRoot.innerHTML = `
      <style>${EDITOR_STYLES}</style>
      <div class="ed-wrap">
        <label class="field">
          <span>${esc(tr(this._hass, "ed_ap"))}</span>
          <select id="f-ap">
            <option value="">${esc(tr(this._hass, "ed_auto"))}</option>
            ${aps
              .map(
                (a) =>
                  `<option value="${esc(a.device_id)}" ${this._config.ap_device_id === a.device_id ? "selected" : ""}>Aruba ${esc(a.name)} (${esc(a.ip || a.model || "")})</option>`
              )
              .join("")}
          </select>
        </label>
        <label class="field">
          <span>${esc(tr(this._hass, "ed_title"))}</span>
          <input id="f-title" type="text" value="${esc(this._config.title || "")}" />
        </label>
        <label class="chk">
          <input id="f-compact" type="checkbox" ${this._config.compact ? "checked" : ""} />
          <span>${esc(tr(this._hass, "ed_compact"))}</span>
        </label>
        <label class="chk">
          <input id="f-more" type="checkbox" ${this._config.allow_more_info !== false ? "checked" : ""} />
          <span>${esc(tr(this._hass, "ed_allow_more_info"))}</span>
        </label>
      </div>
    `;
    this.shadowRoot.getElementById("f-ap")?.addEventListener("change", (e) => this._update("ap_device_id", e.target.value));
    this.shadowRoot.getElementById("f-title")?.addEventListener("input", (e) => this._update("title", e.target.value));
    this.shadowRoot.getElementById("f-compact")?.addEventListener("change", (e) => this._update("compact", e.target.checked));
    this.shadowRoot.getElementById("f-more")?.addEventListener("change", (e) => this._update("allow_more_info", e.target.checked));
  }
}

function _listAllQrOptions(hass, { includeNonGuest = true } = {}) {
  const { qrBundles } = discoverArubaTopology(hass);
  const byEid = new Map();
  for (const b of qrBundles) {
    const isGuest =
      b.is_guest || String(b.network_type || "").toLowerCase() === "guest";
    if (!includeNonGuest && !isGuest) continue;
    byEid.set(b.qr_entity_id, {
      entity_id: b.qr_entity_id,
      label: b.essid,
      disabled: false,
    });
  }
  if (includeNonGuest) {
    const entitiesReg = hass?.entities || {};
    const states = hass?.states || {};
    for (const [eid, reg] of Object.entries(entitiesReg)) {
      if (!reg || byEid.has(eid)) continue;
      const isRegQr =
        eid.startsWith("image.") &&
        reg.platform === DOMAIN &&
        reg.translation_key === "guest_wifi_qr";
      const isSlugQr =
        (reg.platform === DOMAIN || eid.startsWith("image.aruba_")) &&
        eid.startsWith("image.") &&
        /_qr_code(?:_\d+)?$/.test(eid);
      if (!isRegQr && !isSlugQr) continue;
      const ssidSensorEid = eid
        .replace(/^image\./, "sensor.")
        .replace(/_qr_code(_\d+)?$/, "_clients$1");
      const ssidLabel =
        states[ssidSensorEid]?.attributes?.ssid ||
        reg.name ||
        eid.replace(/^image\.aruba_/, "").replace(/_qr_code(?:_\d+)?$/, "");
      const isDisabled = Boolean(reg.disabled_by);
      byEid.set(eid, {
        entity_id: eid,
        label: isDisabled
          ? `${ssidLabel} (${tr(hass, "ed_qr_enable_hint")})`
          : ssidLabel,
        disabled: isDisabled,
      });
    }
  }
  return [...byEid.values()].sort(
    (a, b) => Number(a.disabled) - Number(b.disabled) || a.label.localeCompare(b.label)
  );
}

async function _ensureQrEntityEnabled(hass, entityId) {
  if (!hass || !entityId || typeof hass.callWS !== "function") return;
  const reg = hass?.entities?.[entityId];
  if (reg && reg.disabled_by) {
    try {
      await hass.callWS({
        type: "config/entity_registry/update",
        entity_id: entityId,
        disabled_by: null,
      });
    } catch (_err) {
      // Ignore if caller lacks admin permission or entity is already enabled
    }
  }
}

class ArubaGuestQrCardEditor extends _BaseArubaCardEditor {
  _render() {
    if (!this._hass || !this.shadowRoot) return;
    const qrOptions = _listAllQrOptions(this._hass);
    this.shadowRoot.innerHTML = `
      <style>${EDITOR_STYLES}</style>
      <div class="ed-wrap">
        <label class="field">
          <span>${esc(tr(this._hass, "ed_qr_entity"))}</span>
          <select id="f-ent">
            <option value="">${esc(tr(this._hass, "ed_auto"))}</option>
            ${qrOptions
              .map(
                (opt) =>
                  `<option value="${esc(opt.entity_id)}" ${this._config.entity === opt.entity_id ? "selected" : ""}>${esc(opt.label)}</option>`
              )
              .join("")}
          </select>
        </label>
        <label class="field">
          <span>${esc(tr(this._hass, "ed_title"))}</span>
          <input id="f-title" type="text" value="${esc(this._config.title || "")}" />
        </label>
        <label class="field">
          <span>${esc(tr(this._hass, "ed_subtitle"))}</span>
          <input id="f-sub" type="text" value="${esc(this._config.subtitle || "")}" />
        </label>
        <label class="chk">
          <input id="f-cl" type="checkbox" ${this._config.show_clients ? "checked" : ""} />
          <span>${esc(tr(this._hass, "ed_show_clients"))}</span>
        </label>
        <label class="chk">
          <input id="f-pw" type="checkbox" ${this._config.show_password_chip !== false ? "checked" : ""} />
          <span>${esc(tr(this._hass, "ed_show_pw_chip"))}</span>
        </label>
      </div>
    `;
    this.shadowRoot.getElementById("f-ent")?.addEventListener("change", (e) => {
      const val = e.target.value;
      if (val) _ensureQrEntityEnabled(this._hass, val);
      this._update("entity", val);
    });
    this.shadowRoot.getElementById("f-title")?.addEventListener("input", (e) => this._update("title", e.target.value));
    this.shadowRoot.getElementById("f-sub")?.addEventListener("input", (e) => this._update("subtitle", e.target.value));
    this.shadowRoot.getElementById("f-cl")?.addEventListener("change", (e) => this._update("show_clients", e.target.checked));
    this.shadowRoot.getElementById("f-pw")?.addEventListener("change", (e) => this._update("show_password_chip", e.target.checked));
  }
}

class ArubaGuestControlCardEditor extends _BaseArubaCardEditor {
  _render() {
    if (!this._hass || !this.shadowRoot) return;
    const qrOptions = _listAllQrOptions(this._hass, {
      includeNonGuest: Boolean(this._config.allow_non_guest),
    });
    const curTarget = this._config.qr_entity || this._config.entity || "";
    if (curTarget && !qrOptions.some((opt) => opt.entity_id === curTarget)) {
      const allOpts = _listAllQrOptions(this._hass, { includeNonGuest: true });
      const found = allOpts.find((opt) => opt.entity_id === curTarget);
      qrOptions.push(found || { entity_id: curTarget, label: curTarget, disabled: false });
    }
    this.shadowRoot.innerHTML = `
      <style>${EDITOR_STYLES}</style>
      <div class="ed-wrap">
        <label class="field">
          <span>${esc(tr(this._hass, "ed_qr_entity"))}</span>
          <select id="f-qr">
            <option value="">${esc(tr(this._hass, "ed_auto"))}</option>
            ${qrOptions
              .map(
                (opt) =>
                  `<option value="${esc(opt.entity_id)}" ${curTarget === opt.entity_id ? "selected" : ""}>${esc(opt.label)}</option>`
              )
              .join("")}
          </select>
        </label>
        <label class="field">
          <span>${esc(tr(this._hass, "ed_title"))}</span>
          <input id="f-title" type="text" value="${esc(this._config.title || "")}" />
        </label>
        <label class="chk">
          <input id="f-prev" type="checkbox" ${this._config.show_qr_preview !== false ? "checked" : ""} />
          <span>${esc(tr(this._hass, "ed_show_qr_preview"))}</span>
        </label>
        <label class="chk">
          <input id="f-glist" type="checkbox" ${this._config.show_guest_list !== false ? "checked" : ""} />
          <span>${esc(tr(this._hass, "ed_show_guest_list"))}</span>
        </label>
        <label class="chk">
          <input id="f-non-guest" type="checkbox" ${this._config.allow_non_guest ? "checked" : ""} />
          <span>${esc(tr(this._hass, "ed_allow_non_guest"))}</span>
        </label>
      </div>
    `;
    this.shadowRoot.getElementById("f-qr")?.addEventListener("change", (e) => {
      const val = e.target.value;
      if (val) _ensureQrEntityEnabled(this._hass, val);
      const next = { ...this._config };
      delete next.entity;
      if (!val) delete next.qr_entity;
      else next.qr_entity = val;
      this._config = next;
      fireConfigChanged(this, next);
    });
    this.shadowRoot.getElementById("f-title")?.addEventListener("input", (e) => this._update("title", e.target.value));
    this.shadowRoot.getElementById("f-prev")?.addEventListener("change", (e) => this._update("show_qr_preview", e.target.checked));
    this.shadowRoot.getElementById("f-glist")?.addEventListener("change", (e) => this._update("show_guest_list", e.target.checked));
    this.shadowRoot.getElementById("f-non-guest")?.addEventListener("change", (e) => this._update("allow_non_guest", e.target.checked));
  }
}

// 5. Aruba Wi-Fi Clients Card (<aruba-clients-card>)

function fmtKbps(kbps) {
  const v = Number(kbps);
  if (!Number.isFinite(v) || v <= 0) return "0 kbps";
  if (v >= 1000) return `${(v / 1000).toFixed(v >= 10000 ? 1 : 2)} Mbit/s`;
  return `${Math.round(v)} kbps`;
}

function discoverArubaClients(hass) {
  const states = hass?.states || {};
  const entitiesReg = hass?.entities || {};
  const clients = [];
  const ssidTraffic = [];
  const ssids = new Set();

  for (const [eid, st] of Object.entries(states)) {
    if (!st || !eid) continue;
    const regMeta = entitiesReg[eid];
    const isAruba =
      (regMeta && regMeta.platform === DOMAIN) ||
      eid.startsWith("device_tracker.aruba_") ||
      (eid.startsWith("sensor.aruba_") && eid.includes("_ssid_") && eid.endsWith("_clients"));
    if (!isAruba) continue;

    if (eid.startsWith("sensor.") && eid.includes("_ssid_") && eid.endsWith("_clients")) {
      const a = st.attributes || {};
      const ssidName = a.ssid || a.friendly_name || eid;
      const rx = Number(a.rx_kbps || 0);
      const tx = Number(a.tx_kbps || 0);
      const totalMbps =
        typeof a.total_mbps === "number" ? a.total_mbps : Math.round(((rx + tx) / 1000) * 100) / 100;
      ssidTraffic.push({
        entity_id: eid,
        ssid: String(ssidName),
        clients: Number.isFinite(Number(st.state)) ? Number(st.state) : 0,
        rx_kbps: Number.isFinite(rx) ? rx : 0,
        tx_kbps: Number.isFinite(tx) ? tx : 0,
        total_kbps: (Number.isFinite(rx) ? rx : 0) + (Number.isFinite(tx) ? tx : 0),
        total_mbps: Number.isFinite(totalMbps) ? totalMbps : 0,
      });
      continue;
    }

    if (!eid.startsWith("device_tracker.")) continue;
    const a = st.attributes || {};
    const connected = st.state === "home";
    if (a.essid) ssids.add(String(a.essid));
    const rxKbps = typeof a.rx_kbps === "number" ? Math.round(a.rx_kbps) : null;
    const txKbps = typeof a.tx_kbps === "number" ? Math.round(a.tx_kbps) : null;
    const totalKbps = (rxKbps || 0) + (txKbps || 0);
    const devObj = regMeta?.device_id ? hass?.devices?.[regMeta.device_id] : null;
    const rawName =
      devObj?.name_by_user ||
      devObj?.name ||
      a.host_name ||
      a.friendly_name ||
      eid.replace("device_tracker.aruba_", "");
    const cleanName = String(rawName).replace(/\s+Aruba Wi-Fi$/i, "").trim() || String(rawName);
    clients.push({
      entity_id: eid,
      name: cleanName,
      connected,
      mac: a.mac || null,
      ip: a.ip || null,
      essid: a.essid || null,
      ap: a.access_point || null,
      ap_area: a.ap_area || null,
      band: a.band || null,
      channel: a.channel || null,
      phy_type: a.phy_type || null,
      signal: typeof a.signal === "number" ? a.signal : null,
      speed_mbps: typeof a.speed_mbps === "number" ? a.speed_mbps : null,
      os: a.os || null,
      randomized_mac: Boolean(a.randomized_mac),
      rx_kbps: rxKbps,
      tx_kbps: txKbps,
      total_kbps: totalKbps,
    });
  }

  ssidTraffic.sort((a, b) => b.total_kbps - a.total_kbps || a.ssid.localeCompare(b.ssid));
  return { clients, ssidTraffic, ssids: [...ssids].sort() };
}

function groupAndSortClients(
  clients,
  { by = "ap", sort = "signal", ssid = "", band = "", showOffline = false, search = "" } = {}
) {
  const q = String(search || "").trim().toLowerCase();
  const filtered = (clients || []).filter((c) => {
    if (!showOffline && !c.connected) return false;
    if (ssid && c.essid !== ssid) return false;
    if (band && c.band !== band) return false;
    if (q) {
      const hay = `${c.name || ""} ${c.mac || ""} ${c.ip || ""} ${c.ap_area || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const cmp = {
    signal: (a, b) =>
      (a.signal ?? 999) - (b.signal ?? 999) ||
      String(a.name || "").localeCompare(String(b.name || "")),
    speed: (a, b) =>
      (b.speed_mbps ?? -1) - (a.speed_mbps ?? -1) ||
      String(a.name || "").localeCompare(String(b.name || "")),
    bandwidth: (a, b) =>
      (b.total_kbps ?? 0) - (a.total_kbps ?? 0) ||
      String(a.name || "").localeCompare(String(b.name || "")),
    name: (a, b) => String(a.name || "").localeCompare(String(b.name || "")),
  }[sort] || ((a, b) => String(a.name || "").localeCompare(String(b.name || "")));

  const OFFLINE_KEY = "__aruba_offline__";
  const groupKey = (c) => {
    if (!c.connected) return OFFLINE_KEY;
    if (by === "ssid") return c.essid || "-";
    if (by === "band") return c.band || "-";
    return c.ap || "-";
  };

  const groups = new Map();
  for (const c of filtered) {
    const k = groupKey(c);
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(c);
  }
  return [...groups.entries()]
    .sort((a, b) => {
      if (a[0] === OFFLINE_KEY) return 1;
      if (b[0] === OFFLINE_KEY) return -1;
      return String(a[0]).localeCompare(String(b[0]), undefined, { numeric: true });
    })
    .map(([group, items]) => ({
      group: group === OFFLINE_KEY ? "Offline" : group,
      offline: group === OFFLINE_KEY,
      items: items.sort(cmp),
    }));
}

class ArubaClientsCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {
      group_by: "ap",
      sort: "signal",
      show_offline: false,
      compact: false,
    };
    this._hass = null;
    this._groupBy = "ap";
    this._sort = "signal";
    this._filterSsid = "";
    this._search = "";
    this._skeletonBuilt = false;
    this._lastSig = null;
    this._unsubI18n = null;
  }

  static getStubConfig() {
    return {
      group_by: "ap",
      sort: "signal",
      show_offline: false,
    };
  }

  static getConfigElement() {
    return document.createElement("aruba-clients-card-editor");
  }

  setConfig(config) {
    this._config = {
      group_by: "ap",
      sort: "signal",
      show_offline: false,
      compact: false,
      ...(config || {}),
    };
    this._groupBy = this._config.group_by || "ap";
    this._sort = this._config.sort || "signal";
    this._filterSsid = this._config.filter_ssid || "";
    this._lastSig = null;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (hass) ensureLangLoaded(resolveLang(hass));
    this._render();
  }

  connectedCallback() {
    if (!this._unsubI18n) {
      this._unsubI18n = onI18nLoaded(() => {
        this._lastSig = null;
        this._render();
      });
    }
    if (this._hass) this._render();
  }

  disconnectedCallback() {
    if (this._unsubI18n) {
      this._unsubI18n();
      this._unsubI18n = null;
    }
  }

  getCardSize() {
    return 5;
  }

  _ensureSkeleton() {
    if (this._skeletonBuilt || !this.shadowRoot) return;
    this._skeletonBuilt = true;
    this.shadowRoot.innerHTML = `
      <style>
        ${SHARED_STYLES}
        .toolbar { display:flex; flex-wrap:wrap; gap:6px; margin-bottom:12px; align-items:center; }
        .cl-search { width:100%; box-sizing:border-box; padding:7px 10px; margin-bottom:8px; border-radius:8px; border:1px solid var(--divider-color, rgba(127,127,127,0.28)); background:var(--card-background-color, transparent); color:var(--primary-text-color); font-size:12px; }
        .chip { border:1px solid var(--divider-color, rgba(127,127,127,0.28)); background:transparent; color:var(--primary-text-color); border-radius:999px; padding:4px 10px; font-size:11px; font-weight:600; cursor:pointer; }
        .chip.active { background:var(--primary-color, #03a9f4); color:#fff; border-color:transparent; }
        .grp-hdr { font-size:11px; font-weight:700; text-transform:uppercase; letter-spacing:0.04em; color:var(--secondary-text-color); margin:10px 0 6px; display:flex; justify-content:space-between; }
        .cl-list { display:flex; flex-direction:column; gap:6px; }
        .cl-row { display:flex; align-items:center; justify-content:space-between; gap:8px; padding:8px 10px; border-radius:10px; background:var(--secondary-background-color, rgba(127,127,127,0.08)); }
        .cl-row.compact { padding:6px 8px; }
        .cl-main { min-width:0; flex:1; cursor:pointer; }
        .cl-name { font-size:13px; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
        .cl-meta { font-size:11px; color:var(--secondary-text-color); display:flex; flex-wrap:wrap; gap:6px; margin-top:2px; }
        .cl-right { display:flex; align-items:center; gap:5px; flex-shrink:0; }
        .mac-badge { font-size:10px; font-weight:700; padding:2px 6px; border-radius:999px; white-space:nowrap; background:rgba(3,169,244,0.16); color:var(--info-color, #0288d1); }
      </style>
      <ha-card>
        <div id="cl-hdr"></div>
        <input class="cl-search" id="cl-search" type="search" />
        <div id="cl-body"></div>
      </ha-card>
    `;
    const searchInput = this.shadowRoot.getElementById("cl-search");
    if (searchInput) {
      searchInput.addEventListener("input", (e) => {
        this._search = e.target.value || "";
        this._render();
      });
    }
  }

  _render() {
    if (!this.shadowRoot || !this._hass) return;
    this._ensureSkeleton();
    const { clients, ssids } = discoverArubaClients(this._hass);
    const onlineCount = clients.filter((c) => c.connected).length;
    const groups = groupAndSortClients(clients, {
      by: this._groupBy,
      sort: this._sort,
      ssid: this._filterSsid,
      band: this._config.filter_band || "",
      showOffline: Boolean(this._config.show_offline),
      search: this._search,
    });

    const title = this._config.title || tr(this._hass, "clients_card_default");
    const sig = JSON.stringify([
      i18nSig(this._hass),
      title,
      Boolean(this._config.compact),
      Boolean(this._config.show_offline),
      this._groupBy,
      this._sort,
      this._filterSsid,
      this._search,
      onlineCount,
      ssids,
      groups,
    ]);
    if (sig === this._lastSig) return;
    this._lastSig = sig;

    const searchInput = this.shadowRoot.getElementById("cl-search");
    if (searchInput) {
      searchInput.placeholder = tr(this._hass, "search_clients_placeholder");
      if (searchInput.value !== this._search) searchInput.value = this._search;
    }

    const sigColor = (s) => {
      if (s === null || s === undefined) return "var(--secondary-text-color)";
      if (s >= 30) return "var(--success-color, #43a047)";
      if (s >= 20) return "var(--warning-color, #ffa600)";
      return "var(--error-color, #db4437)";
    };

    const hdrEl = this.shadowRoot.getElementById("cl-hdr");
    if (hdrEl) {
      hdrEl.innerHTML = `
        <div class="hdr">
          <div class="hdr-left">
            <div class="icon-badge"><ha-icon icon="mdi:devices"></ha-icon></div>
            <div>
              <div class="title">${esc(title)}</div>
              <div class="sub">${esc(tr(this._hass, "clients"))}: ${onlineCount}</div>
            </div>
          </div>
          <span class="pill ok">${esc(tr(this._hass, "online"))}</span>
        </div>
      `;
    }

    const bodyEl = this.shadowRoot.getElementById("cl-body");
    if (!bodyEl) return;
    const rowCls = this._config.compact ? "cl-row compact" : "cl-row";
    bodyEl.innerHTML = `
      <div class="toolbar">
        ${[
          ["ap", tr(this._hass, "group_ap")],
          ["ssid", tr(this._hass, "group_ssid")],
          ["band", tr(this._hass, "group_band")],
        ]
          .map(
            ([k, lbl]) =>
              `<button class="chip ${this._groupBy === k ? "active" : ""}" data-grp="${esc(k)}" type="button">${esc(lbl)}</button>`
          )
          .join("")}
        ${[
          ["signal", tr(this._hass, "sort_signal")],
          ["speed", tr(this._hass, "sort_speed")],
          ["bandwidth", tr(this._hass, "sort_bandwidth")],
          ["name", tr(this._hass, "sort_name")],
        ]
          .map(
            ([k, lbl]) =>
              `<button class="chip ${this._sort === k ? "active" : ""}" data-srt="${esc(k)}" type="button">${esc(lbl)}</button>`
          )
          .join("")}
        ${ssids
          .map(
            (s) =>
              `<button class="chip ${this._filterSsid === s ? "active" : ""}" data-ssid="${esc(s)}" type="button">${esc(s)}</button>`
          )
          .join("")}
      </div>
      ${
        groups.length === 0
          ? `<div class="sub" style="padding:10px 0">${esc(tr(this._hass, "no_clients_match"))}</div>`
          : groups
              .map(
                (g) => `
                <div class="grp-hdr"><span>${esc(g.offline ? tr(this._hass, "offline") : g.group)}</span><span>${g.items.length}</span></div>
                <div class="cl-list">
                  ${g.items
                    .map(
                      (c) => `
                        <div class="${rowCls}">
                          <div class="cl-main" data-eid="${esc(c.entity_id)}">
                            <div class="cl-name">${esc(c.name)}</div>
                            <div class="cl-meta">
                              ${c.essid ? `<span>${esc(c.essid)}</span>` : ""}
                              ${c.ap_area ? `<span>${esc(c.ap_area)}</span>` : ""}
                              ${c.band ? `<span>${esc(c.band)}</span>` : ""}
                              ${c.channel ? `<span>ch ${esc(c.channel)}</span>` : ""}
                              ${c.signal !== null ? `<span style="color:${sigColor(c.signal)};font-weight:700">${c.signal} dB</span>` : ""}
                              ${c.speed_mbps !== null ? `<span>${c.speed_mbps} Mbps</span>` : ""}
                              ${c.total_kbps > 0 ? `<span>↓${fmtKbps(c.rx_kbps)} ↑${fmtKbps(c.tx_kbps)}</span>` : ""}
                            </div>
                          </div>
                          ${
                            c.randomized_mac
                              ? `<div class="cl-right"><span class="mac-badge">${esc(tr(this._hass, "badge_private_mac"))}</span></div>`
                              : ""
                          }
                        </div>
                      `
                    )
                    .join("")}
                </div>
              `
              )
              .join("")
      }
    `;

    bodyEl.querySelectorAll("button[data-grp]").forEach((btn) => {
      btn.addEventListener("click", () => {
        this._groupBy = btn.getAttribute("data-grp") || "ap";
        this._render();
      });
    });
    bodyEl.querySelectorAll("button[data-srt]").forEach((btn) => {
      btn.addEventListener("click", () => {
        this._sort = btn.getAttribute("data-srt") || "signal";
        this._render();
      });
    });
    bodyEl.querySelectorAll("button[data-ssid]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const s = btn.getAttribute("data-ssid") || "";
        this._filterSsid = this._filterSsid === s ? "" : s;
        this._render();
      });
    });
    bodyEl.querySelectorAll(".cl-main[data-eid]").forEach((el) => {
      el.addEventListener("click", () => fireMoreInfo(this, el.getAttribute("data-eid")));
    });
  }
}

class ArubaClientsCardEditor extends _BaseArubaCardEditor {
  _render() {
    if (!this._hass || !this.shadowRoot) return;
    this.shadowRoot.innerHTML = `
      <style>${EDITOR_STYLES}</style>
      <div class="ed-wrap">
        <label class="field">
          <span>${esc(tr(this._hass, "ed_title"))}</span>
          <input id="f-title" type="text" value="${esc(this._config.title || "")}" />
        </label>
        <label class="field">
          <span>${esc(tr(this._hass, "ed_group_by"))}</span>
          <select id="f-grp">
            <option value="ap" ${(this._config.group_by || "ap") === "ap" ? "selected" : ""}>${esc(tr(this._hass, "group_ap"))}</option>
            <option value="ssid" ${this._config.group_by === "ssid" ? "selected" : ""}>${esc(tr(this._hass, "group_ssid"))}</option>
            <option value="band" ${this._config.group_by === "band" ? "selected" : ""}>${esc(tr(this._hass, "group_band"))}</option>
          </select>
        </label>
        <label class="field">
          <span>${esc(tr(this._hass, "ed_sort"))}</span>
          <select id="f-sort">
            <option value="signal" ${(this._config.sort || "signal") === "signal" ? "selected" : ""}>${esc(tr(this._hass, "sort_signal"))}</option>
            <option value="speed" ${this._config.sort === "speed" ? "selected" : ""}>${esc(tr(this._hass, "sort_speed"))}</option>
            <option value="bandwidth" ${this._config.sort === "bandwidth" ? "selected" : ""}>${esc(tr(this._hass, "sort_bandwidth"))}</option>
            <option value="name" ${this._config.sort === "name" ? "selected" : ""}>${esc(tr(this._hass, "sort_name"))}</option>
          </select>
        </label>
        <label class="chk">
          <input id="f-off" type="checkbox" ${this._config.show_offline ? "checked" : ""} />
          <span>${esc(tr(this._hass, "ed_show_offline"))}</span>
        </label>
      </div>
    `;
    this.shadowRoot.getElementById("f-title")?.addEventListener("input", (e) => this._update("title", e.target.value));
    this.shadowRoot.getElementById("f-grp")?.addEventListener("change", (e) => this._update("group_by", e.target.value));
    this.shadowRoot.getElementById("f-sort")?.addEventListener("change", (e) => this._update("sort", e.target.value));
    this.shadowRoot.getElementById("f-off")?.addEventListener("change", (e) => this._update("show_offline", e.target.checked));
  }
}

// 6. Aruba Wi-Fi Bandwidth Card (<aruba-bandwidth-card>)

class ArubaBandwidthCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = { title: "", top_n: 10, show_ssids: true, hide_empty_ssids: true };
    this._hass = null;
    this._lastSig = null;
    this._unsubI18n = null;
  }

  connectedCallback() {
    if (!this._unsubI18n) {
      this._unsubI18n = onI18nLoaded(() => {
        this._lastSig = null;
        this._render();
      });
    }
    if (this._hass) {
      ensureLangLoaded(resolveLang(this._hass));
      this._render();
    }
  }

  disconnectedCallback() {
    if (this._unsubI18n) {
      this._unsubI18n();
      this._unsubI18n = null;
    }
  }

  static getConfigElement() {
    return document.createElement("aruba-bandwidth-card-editor");
  }

  static getStubConfig() {
    return { title: "", top_n: 10, show_ssids: true, hide_empty_ssids: true };
  }

  setConfig(config) {
    this._config = {
      title: "",
      top_n: 10,
      show_ssids: true,
      hide_empty_ssids: true,
      ...(config || {}),
    };
    this._lastSig = null;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    ensureLangLoaded(resolveLang(hass));
    this._render();
  }

  getCardSize() {
    return 5;
  }

  _render() {
    if (!this.shadowRoot || !this._hass) return;
    const { clients, ssidTraffic } = discoverArubaClients(this._hass);
    const visibleSsids =
      this._config.hide_empty_ssids !== false
        ? ssidTraffic.filter((s) => s.clients > 0 || s.total_kbps > 0)
        : ssidTraffic;
    const rawTopN = this._config.top_n;
    const isBlankTopN =
      rawTopN === null || rawTopN === undefined || String(rawTopN).trim() === "";
    const parsedTopN = isBlankTopN ? NaN : Number(rawTopN);
    const topN = Number.isFinite(parsedTopN)
      ? Math.max(1, Math.min(50, Math.floor(parsedTopN)))
      : 10;
    const onlineClients = clients.filter((c) => c.connected);
    const topClients = [...onlineClients]
      .sort((a, b) => (b.total_kbps || 0) - (a.total_kbps || 0) || String(a.name).localeCompare(String(b.name)))
      .slice(0, topN);
    const maxSsidKbps = Math.max(1, ...visibleSsids.map((s) => s.total_kbps || 0));
    const maxClientKbps = Math.max(1, ...topClients.map((c) => c.total_kbps || 0));
    const totalClusterKbps = ssidTraffic.reduce((acc, s) => acc + (s.total_kbps || 0), 0);
    const title = this._config.title || tr(this._hass, "bandwidth_card_default");
    const sig = JSON.stringify([
      i18nSig(this._hass),
      title,
      this._config.show_ssids !== false,
      onlineClients.length,
      totalClusterKbps,
      visibleSsids,
      topClients,
    ]);
    if (sig === this._lastSig) return;
    this._lastSig = sig;

    this.shadowRoot.innerHTML = `
      <style>
        ${SHARED_STYLES}
        .sec-title { font-size:11px; font-weight:700; text-transform:uppercase; letter-spacing:0.04em; color:var(--secondary-text-color); margin:12px 0 6px; }
        .bw-list { display:flex; flex-direction:column; gap:7px; }
        .bw-row { padding:8px 10px; border-radius:10px; background:var(--secondary-background-color, rgba(127,127,127,0.08)); }
        .bw-top { display:flex; align-items:center; justify-content:space-between; gap:8px; }
        .bw-name { font-size:13px; font-weight:600; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; min-width:0; flex:1; cursor:pointer; }
        .bw-val { font-size:12px; font-weight:700; color:var(--primary-color, #03a9f4); white-space:nowrap; }
        .bw-meta { font-size:11px; color:var(--secondary-text-color); display:flex; justify-content:space-between; gap:8px; margin-top:2px; }
        .bar-track { height:5px; border-radius:999px; background:rgba(127,127,127,0.2); overflow:hidden; margin-top:5px; }
        .bar-fill { height:100%; border-radius:999px; background:var(--primary-color, #03a9f4); transition:width 0.3s ease; }
      </style>
      <ha-card>
        <div class="hdr">
          <div class="hdr-left">
            <div class="icon-badge"><ha-icon icon="mdi:chart-bar"></ha-icon></div>
            <div>
              <div class="title">${esc(title)}</div>
              <div class="sub">${esc(fmtKbps(totalClusterKbps))}</div>
            </div>
          </div>
          <span class="pill ok">${esc(tr(this._hass, "clients"))}: ${onlineClients.length}</span>
        </div>
        ${
          this._config.show_ssids !== false && visibleSsids.length > 0
            ? `
            <div class="sec-title">${esc(tr(this._hass, "bw_by_ssid"))}</div>
            <div class="bw-list">
              ${visibleSsids
                .map((s) => {
                  const pct = Math.min(100, Math.round(((s.total_kbps || 0) / maxSsidKbps) * 100));
                  return `
                    <div class="bw-row">
                      <div class="bw-top">
                        <div class="bw-name" data-eid="${esc(s.entity_id)}">${esc(s.ssid)}</div>
                        <div class="bw-val">${esc(fmtKbps(s.total_kbps))}</div>
                      </div>
                      <div class="bw-meta">
                        <span>${esc(tr(this._hass, "clients"))}: ${s.clients}</span>
                        <span>↓ ${esc(fmtKbps(s.rx_kbps))} · ↑ ${esc(fmtKbps(s.tx_kbps))}</span>
                      </div>
                      <div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div>
                    </div>
                  `;
                })
                .join("")}
            </div>
          `
            : ""
        }
        <div class="sec-title">${esc(tr(this._hass, "bw_top_clients"))}</div>
        ${
          topClients.length === 0
            ? `<div class="sub" style="padding:8px 0">${esc(tr(this._hass, "no_clients_match"))}</div>`
            : `
            <div class="bw-list">
              ${topClients
                .map((c) => {
                  const pct = Math.min(100, Math.round(((c.total_kbps || 0) / maxClientKbps) * 100));
                  return `
                    <div class="bw-row">
                      <div class="bw-top">
                        <div class="bw-name" data-eid="${esc(c.entity_id)}">${esc(c.name)}</div>
                        <div class="bw-val">${esc(fmtKbps(c.total_kbps))}</div>
                      </div>
                      <div class="bw-meta">
                        <span>${esc(c.essid || "-")} · ${esc(c.ap || "-")}${c.randomized_mac ? ` · ${esc(tr(this._hass, "badge_private_mac"))}` : ""}</span>
                        <span>↓ ${esc(fmtKbps(c.rx_kbps))} · ↑ ${esc(fmtKbps(c.tx_kbps))}</span>
                      </div>
                      <div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div>
                    </div>
                  `;
                })
                .join("")}
            </div>
          `
        }
      </ha-card>
    `;

    this.shadowRoot.querySelectorAll(".bw-name[data-eid]").forEach((el) => {
      el.addEventListener("click", () => fireMoreInfo(this, el.getAttribute("data-eid")));
    });
  }
}

class ArubaBandwidthCardEditor extends _BaseArubaCardEditor {
  _render() {
    if (!this._hass || !this.shadowRoot) return;
    this.shadowRoot.innerHTML = `
      <style>${EDITOR_STYLES}</style>
      <div class="ed-wrap">
        <label class="field">
          <span>${esc(tr(this._hass, "ed_title"))}</span>
          <input id="f-title" type="text" value="${esc(this._config.title || "")}" />
        </label>
        <label class="field">
          <span>${esc(tr(this._hass, "ed_top_n"))}</span>
          <input id="f-top" type="number" min="1" max="50" value="${Number(this._config.top_n || 10)}" />
        </label>
        <label class="chk">
          <input id="f-ssids" type="checkbox" ${this._config.show_ssids !== false ? "checked" : ""} />
          <span>${esc(tr(this._hass, "ed_show_ssids"))}</span>
        </label>
        <label class="chk">
          <input id="f-hide-empty" type="checkbox" ${this._config.hide_empty_ssids !== false ? "checked" : ""} />
          <span>${esc(tr(this._hass, "ed_hide_empty_ssids"))}</span>
        </label>
      </div>
    `;
    this.shadowRoot.getElementById("f-title")?.addEventListener("input", (e) => this._update("title", e.target.value));
    this.shadowRoot.getElementById("f-top")?.addEventListener("change", (e) => this._update("top_n", Number(e.target.value || 10)));
    this.shadowRoot.getElementById("f-ssids")?.addEventListener("change", (e) => this._update("show_ssids", e.target.checked));
    this.shadowRoot.getElementById("f-hide-empty")?.addEventListener("change", (e) => this._update("hide_empty_ssids", e.target.checked));
  }
}

class ArubaQrCodeCard extends ArubaGuestQrCard {
  static getConfigElement() {
    return document.createElement("aruba-qr-code-card-editor");
  }
}

class ArubaQrCodeCardEditor extends ArubaGuestQrCardEditor {}

class ArubaLegacyGuestQrCardEditor extends ArubaGuestQrCardEditor {
  _render() {
    super._render();
    if (!this.shadowRoot) return;
    const wrap = this.shadowRoot.querySelector(".ed-wrap");
    if (wrap && !this.shadowRoot.getElementById("legacy-qr-warn")) {
      const note = document.createElement("div");
      note.id = "legacy-qr-warn";
      note.style.cssText =
        "padding:8px 10px;border-radius:8px;background:rgba(255,166,0,0.14);border-left:3px solid var(--warning-color,#ffa600);font-size:12px;margin-bottom:4px;";
      note.textContent =
        "Deprecated tag: custom:aruba-guest-qr-card - please switch to custom:aruba-qr-code-card.";
      wrap.prepend(note);
    }
  }
}

function defineOnce(tag, cls) {
  if (!customElements.get(tag)) {
    customElements.define(tag, cls);
  }
}

defineOnce("aruba-cluster-card", ArubaClusterCard);
defineOnce("aruba-cluster-card-editor", ArubaClusterCardEditor);
defineOnce("aruba-ap-card", ArubaApCard);
defineOnce("aruba-ap-card-editor", ArubaApCardEditor);
defineOnce("aruba-qr-code-card", ArubaQrCodeCard);
defineOnce("aruba-qr-code-card-editor", ArubaQrCodeCardEditor);
defineOnce("aruba-guest-qr-card", ArubaGuestQrCard);
defineOnce("aruba-guest-qr-card-editor", ArubaLegacyGuestQrCardEditor);
defineOnce("aruba-guest-control-card", ArubaGuestControlCard);
defineOnce("aruba-guest-control-card-editor", ArubaGuestControlCardEditor);
defineOnce("aruba-clients-card", ArubaClientsCard);
defineOnce("aruba-clients-card-editor", ArubaClientsCardEditor);
defineOnce("aruba-bandwidth-card", ArubaBandwidthCard);
defineOnce("aruba-bandwidth-card-editor", ArubaBandwidthCardEditor);

function _isArubaEntity(hass, entityId) {
  if (!entityId || typeof entityId !== "string") return false;
  const reg = hass?.entities?.[entityId];
  if (reg && reg.platform) return reg.platform === DOMAIN;
  const objId = entityId.split(".")[1] || "";
  return objId.startsWith("aruba_");
}

window.customCards = window.customCards || [];
const CARD_CATALOG = [
  {
    type: "aruba-cluster-card",
    name: "Aruba Cluster Card",
    description: "Cluster / Site Wi-Fi overview, live throughput, SSID client counts, and Access Point status.",
    preview: true,
    documentationURL: "https://github.com/MixasikM/ha-aruba-instant",
    getEntitySuggestion: (hass, entityId) => {
      if (!_isArubaEntity(hass, entityId)) return null;
      if (
        entityId.startsWith("sensor.") &&
        (entityId.endsWith("_total_clients") ||
          entityId.endsWith("_master_ap") ||
          entityId.endsWith("_throughput_in") ||
          entityId.endsWith("_throughput_out"))
      ) {
        const devId = hass?.entities?.[entityId]?.device_id || "";
        return { config: { type: "custom:aruba-cluster-card", ...(devId ? { hub_device_id: devId } : {}) } };
      }
      return null;
    },
  },
  {
    type: "aruba-ap-card",
    name: "Aruba Access Point Card",
    description: "Read-only Access Point RF telemetry (2.4/5/6 GHz channels, airtime, TX power, noise floor), CPU, RAM, and Ethernet uplink.",
    preview: true,
    documentationURL: "https://github.com/MixasikM/ha-aruba-instant",
    getEntitySuggestion: (hass, entityId) => {
      if (!_isArubaEntity(hass, entityId)) return null;
      if (
        (entityId.startsWith("binary_sensor.") && entityId.endsWith("_online")) ||
        (entityId.startsWith("sensor.") &&
          (entityId.endsWith("_cpu_utilization") || entityId.endsWith("_5ghz_utilization")))
      ) {
        const devId = hass?.entities?.[entityId]?.device_id || "";
        return { config: { type: "custom:aruba-ap-card", ...(devId ? { ap_device_id: devId } : {}) } };
      }
      return null;
    },
  },
  {
    type: "aruba-qr-code-card",
    name: "Aruba Wi-Fi QR Card",
    description: "Wall-tablet kiosk card displaying a scannable Wi-Fi QR code for any SSID, with no toggles or popups.",
    preview: true,
    documentationURL: "https://github.com/MixasikM/ha-aruba-instant",
    getEntitySuggestion: (hass, entityId) => {
      if (!_isArubaEntity(hass, entityId) || !entityId.startsWith("image.")) return null;
      return { config: { type: "custom:aruba-qr-code-card", entity: entityId } };
    },
  },
  {
    type: "aruba-guest-control-card",
    name: "Aruba Guest Wi-Fi Control Card",
    description: "Admin Guest Wi-Fi broadcast toggle, connected guest counter, 1-click random password rotation, and custom password form.",
    preview: true,
    documentationURL: "https://github.com/MixasikM/ha-aruba-instant",
    getEntitySuggestion: (hass, entityId) => {
      if (!_isArubaEntity(hass, entityId)) return null;
      if (entityId.startsWith("image.")) {
        return { config: { type: "custom:aruba-guest-control-card", qr_entity: entityId } };
      }
      if (entityId.startsWith("switch.") && entityId.includes("_ssid_") && entityId.endsWith("_enabled")) {
        return { config: { type: "custom:aruba-guest-control-card", switch_entity: entityId } };
      }
      return null;
    },
  },
  {
    type: "aruba-clients-card",
    name: "Aruba Wi-Fi Clients Card",
    description: "Connected Wi-Fi clients grouped by AP, SSID, or band with room area, signal, Private MAC badge, and live traffic.",
    preview: true,
    documentationURL: "https://github.com/MixasikM/ha-aruba-instant",
    getEntitySuggestion: (hass, entityId) => {
      if (!_isArubaEntity(hass, entityId)) return null;
      if (entityId.startsWith("device_tracker.")) {
        return { config: { type: "custom:aruba-clients-card" } };
      }
      return null;
    },
  },
  {
    type: "aruba-bandwidth-card",
    name: "Aruba Bandwidth Card",
    description: "Per-SSID throughput bars and Top Bandwidth Consumers list built on live client traffic telemetry.",
    preview: true,
    documentationURL: "https://github.com/MixasikM/ha-aruba-instant",
    getEntitySuggestion: (hass, entityId) => {
      if (!_isArubaEntity(hass, entityId)) return null;
      if (
        entityId.startsWith("sensor.") &&
        ((entityId.includes("_ssid_") && entityId.endsWith("_clients")) ||
          entityId.endsWith("_throughput_in") ||
          entityId.endsWith("_throughput_out"))
      ) {
        return { config: { type: "custom:aruba-bandwidth-card" } };
      }
      return null;
    },
  },
];

for (const entry of CARD_CATALOG) {
  if (!window.customCards.some((c) => c && c.type === entry.type)) {
    window.customCards.push(entry);
  }
}
