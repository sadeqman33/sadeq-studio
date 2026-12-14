#!/usr/bin/env node
/**
 * Server-side ElevenLabs SDK client for Sadeq Studio.
 *
 * - Loads `.env` into `process.env` BEFORE importing `@elevenlabs/elevenlabs-js`
 *   so `ELEVENLABS_API_KEY` reaches the process environment cleanly.
 * - Never prints, logs, or returns `ELEVENLABS_API_KEY`.
 * - Runs strictly server-side (never bundled into browser-facing JS).
 * - Follows official ElevenLabs text-to-speech (`eleven_v4`) and
 *   sound-effects (`eleven_text_to_sound_v3`) SDK patterns.
 */

import fs from "node:fs";
import path from "node:path";
import { Readable } from "node:stream";
import { pipeline } from "node:stream/promises";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

export const DEFAULT_VOICE_ID = "JBFqnCBsd6RMkjVDRZzb"; // George (pre-made)
export const DEFAULT_TTS_MODEL = "eleven_v4";
export const DEFAULT_SFX_MODEL = "eleven_text_to_sound_v3";
export const DEFAULT_OUTPUT_FORMAT = "mp3_44100_128";
export const HOSTED_MCP_URL = "https://api.us.elevenlabs.io/v1/mcp";

const KEY_RE = /^[A-Za-z_][A-Za-z0-9_]*$/;

function stripInlineComment(value) {
  let out = "";
  let escaped = false;
  for (let i = 0; i < value.length; i += 1) {
    const ch = value[i];
    if (escaped) {
      out += ch;
      escaped = false;
      continue;
    }
    if (ch === "\\") {
      out += ch;
      escaped = true;
      continue;
    }
    if (ch === "#" && (i === 0 || /\s/.test(value[i - 1]))) {
      break;
    }
    out += ch;
  }
  return out.trim();
}

function parseEnvValue(raw) {
  const val = raw.trim();
  if (!val) return "";
  if (val.length >= 2 && val[0] === val[val.length - 1] && (val[0] === '"' || val[0] === "'")) {
    const quote = val[0];
    let inner = val.slice(1, -1);
    if (quote === '"') {
      inner = inner
        .replace(/\\n/g, "\n")
        .replace(/\\r/g, "\r")
        .replace(/\\t/g, "\t")
        .replace(/\\"/g, '"')
        .replace(/\\\\/g, "\\");
    }
    return inner;
  }
  return stripInlineComment(val);
}

/**
 * Load `.env` into `process.env` before importing the ElevenLabs SDK.
 * Returns only loaded variable names (never secret values).
 */
export function loadEnvFile(envPath = null, { override = false } = {}) {
  const resolved = envPath
    ? path.resolve(envPath)
    : process.env.SADEQ_ENV_FILE && process.env.SADEQ_ENV_FILE.trim()
      ? path.resolve(process.env.SADEQ_ENV_FILE.trim())
      : path.join(__dirname, ".env");

  if (!fs.existsSync(resolved)) {
    return [];
  }
  let stat;
  try {
    stat = fs.statSync(resolved);
  } catch {
    return [];
  }
  if (!stat.isFile()) {
    return [];
  }

  let text;
  try {
    text = fs.readFileSync(resolved, "utf8");
  } catch {
    return [];
  }

  const loaded = [];
  for (const rawLine of text.split(/\r?\n/)) {
    let line = rawLine.trim();
    if (!line || line.startsWith("#")) continue;
    if (line.startsWith("export ") && line.length > 7) {
      line = line.slice(7).trim();
    }
    const eq = line.indexOf("=");
    if (eq <= 0) continue;
    const key = line.slice(0, eq).trim();
    if (!KEY_RE.test(key)) continue;
    const value = parseEnvValue(line.slice(eq + 1));
    const existing = process.env[key];
    if (!override && existing !== undefined && String(existing).trim() !== "") {
      continue;
    }
    process.env[key] = value;
    loaded.push(key);
  }
  return loaded;
}

// Ensure `.env` reaches `process.env` BEFORE `@elevenlabs/elevenlabs-js` is imported.
loadEnvFile();

let _sdkModulePromise = null;

async function getSdkModule() {
  if (!_sdkModulePromise) {
    _sdkModulePromise = import("@elevenlabs/elevenlabs-js");
  }
  return _sdkModulePromise;
}

function getSdkPackageMeta() {
  const pkgPath = path.join(__dirname, "node_modules", "@elevenlabs", "elevenlabs-js", "package.json");
  try {
    const raw = JSON.parse(fs.readFileSync(pkgPath, "utf8"));
    return {
      name: raw.name || "@elevenlabs/elevenlabs-js",
      version: raw.version || null,
    };
  } catch {
    return { name: "@elevenlabs/elevenlabs-js", version: null };
  }
}

export function sanitizeText(text) {
  let out = String(text ?? "");
  const key = (process.env.ELEVENLABS_API_KEY || "").trim();
  if (key && key.length >= 6) {
    out = out.split(key).join("[REDACTED]");
  }
  return out;
}

export function isConfigured() {
  return Boolean(process.env.ELEVENLABS_API_KEY && process.env.ELEVENLABS_API_KEY.trim());
}

export async function createElevenLabsClient() {
  loadEnvFile();
  if (!isConfigured()) {
    throw new Error(
      "ELEVENLABS_API_KEY is not configured. Run `npx -y @elevenlabs/cli@latest onboard init` in the Sadeq Studio folder first."
    );
  }
  const { ElevenLabsClient } = await getSdkModule();
  // Reads ELEVENLABS_API_KEY automatically from process.env
  return new ElevenLabsClient();
}

async function writeAudioStreamToFile(audioStream, outPath) {
  const target = path.resolve(outPath);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  const tmpPath = `${target}.${process.pid}.${Date.now()}.tmp`;

  try {
    if (audioStream instanceof Uint8Array || Buffer.isBuffer(audioStream)) {
      fs.writeFileSync(tmpPath, audioStream);
    } else if (audioStream && typeof audioStream.getReader === "function") {
      // Web ReadableStream returned by @elevenlabs/elevenlabs-js convert()
      const nodeReadable = Readable.fromWeb(audioStream);
      await pipeline(nodeReadable, fs.createWriteStream(tmpPath));
    } else if (audioStream && typeof audioStream.pipe === "function") {
      await pipeline(audioStream, fs.createWriteStream(tmpPath));
    } else if (audioStream && typeof audioStream[Symbol.asyncIterator] === "function") {
      const nodeReadable = Readable.from(audioStream);
      await pipeline(nodeReadable, fs.createWriteStream(tmpPath));
    } else {
      throw new Error("Unexpected audio stream type returned by ElevenLabs SDK");
    }

    const stat = fs.statSync(tmpPath);
    if (!stat.isFile() || stat.size <= 0) {
      throw new Error("ElevenLabs returned an empty audio stream");
    }
    fs.renameSync(tmpPath, target);
    return stat.size;
  } catch (err) {
    try {
      if (fs.existsSync(tmpPath)) fs.unlinkSync(tmpPath);
    } catch {
      // ignore cleanup error
    }
    throw err;
  }
}

export async function getStatus() {
  loadEnvFile();
  const meta = getSdkPackageMeta();
  let sdkAvailable = false;
  let sdkError = null;
  try {
    const mod = await getSdkModule();
    sdkAvailable = typeof mod?.ElevenLabsClient === "function";
  } catch (err) {
    sdkAvailable = false;
    sdkError = sanitizeText(err?.message || String(err));
  }

  const configured = isConfigured();
  return {
    ok: true,
    provider: "ElevenLabs",
    configured,
    sdk_available: sdkAvailable,
    sdk_package: meta.name,
    sdk_version: meta.version,
    default_voice_id: DEFAULT_VOICE_ID,
    default_tts_model: DEFAULT_TTS_MODEL,
    default_sfx_model: DEFAULT_SFX_MODEL,
    default_output_format: DEFAULT_OUTPUT_FORMAT,
    mcp_url: HOSTED_MCP_URL,
    ...(sdkError ? { sdk_error: sdkError } : {}),
  };
}

export async function listVoices(options = {}) {
  const client = await createElevenLabsClient();
  const response = await client.voices.getAll();
  const rawVoices = Array.isArray(response?.voices) ? response.voices : [];
  const categoryFilter = options.category ? String(options.category).trim().toLowerCase() : "";
  const searchFilter = options.search ? String(options.search).trim().toLowerCase() : "";

  const voices = [];
  for (const v of rawVoices) {
    if (!v || typeof v !== "object") continue;
    const voiceId = String(v.voiceId || v.voice_id || "").trim();
    if (!voiceId) continue;
    const name = String(v.name || voiceId).trim();
    const category = String(v.category || "").trim();
    const description = v.description ? String(v.description).trim() : "";
    const labels = v.labels && typeof v.labels === "object" ? v.labels : {};
    const previewUrl = v.previewUrl || v.preview_url || null;

    if (categoryFilter && category.toLowerCase() !== categoryFilter) continue;
    if (searchFilter) {
      const hay = `${name} ${description} ${category} ${Object.values(labels).join(" ")}`.toLowerCase();
      if (!hay.includes(searchFilter)) continue;
    }

    voices.push({
      voice_id: voiceId,
      name,
      category,
      description,
      labels,
      preview_url: previewUrl,
    });
  }

  return {
    ok: true,
    provider: "ElevenLabs",
    count: voices.length,
    voices,
  };
}

export async function generateVoiceover(params) {
  const text = typeof params?.text === "string" ? params.text.trim() : "";
  if (!text || text.length > 5000) {
    throw new Error("text must be a non-empty string of 1..5000 characters");
  }
  const outPath = typeof params?.out_path === "string" ? params.out_path.trim() : "";
  if (!outPath) {
    throw new Error("out_path is required");
  }

  const voiceId = String(params.voice_id || DEFAULT_VOICE_ID).trim() || DEFAULT_VOICE_ID;
  const modelId = String(params.model_id || DEFAULT_TTS_MODEL).trim() || DEFAULT_TTS_MODEL;
  const outputFormat = String(params.output_format || DEFAULT_OUTPUT_FORMAT).trim() || DEFAULT_OUTPUT_FORMAT;

  const requestOpts = {
    text,
    modelId,
    outputFormat,
  };

  // Per ElevenLabs text-to-speech skill: language_code is not supported on eleven_multilingual_v2
  if (params.language_code && modelId !== "eleven_multilingual_v2") {
    requestOpts.languageCode = String(params.language_code).trim();
  }
  if (params.apply_text_normalization) {
    requestOpts.applyTextNormalization = String(params.apply_text_normalization).trim();
  }

  const isV4 = modelId === "eleven_v4" || modelId === "eleven_v4_turbo";
  const voiceSettings = {};
  if (params.stability !== undefined && params.stability !== null) {
    voiceSettings.stability = Number(params.stability);
  }
  if (params.similarity_boost !== undefined && params.similarity_boost !== null) {
    voiceSettings.similarityBoost = Number(params.similarity_boost);
  }
  if (!isV4) {
    if (params.style !== undefined && params.style !== null) {
      voiceSettings.style = Number(params.style);
    }
    if (params.speed !== undefined && params.speed !== null) {
      voiceSettings.speed = Number(params.speed);
    }
    if (params.use_speaker_boost !== undefined && params.use_speaker_boost !== null) {
      voiceSettings.useSpeakerBoost = Boolean(params.use_speaker_boost);
    }
  }
  if (Object.keys(voiceSettings).length > 0) {
    requestOpts.voiceSettings = voiceSettings;
  }

  const client = await createElevenLabsClient();
  const audio = await client.textToSpeech.convert(voiceId, requestOpts);
  const bytes = await writeAudioStreamToFile(audio, outPath);

  return {
    ok: true,
    provider: "ElevenLabs",
    path: path.resolve(outPath),
    bytes,
    voice_id: voiceId,
    model_id: modelId,
    output_format: outputFormat,
    language_code: requestOpts.languageCode || null,
    text_chars: text.length,
  };
}

export async function generateSfx(params) {
  const prompt = typeof params?.prompt === "string" ? params.prompt.trim() : "";
  if (!prompt || prompt.length > 2000) {
    throw new Error("prompt must be a non-empty string of 1..2000 characters");
  }
  const outPath = typeof params?.out_path === "string" ? params.out_path.trim() : "";
  if (!outPath) {
    throw new Error("out_path is required");
  }

  const modelId = String(params.model_id || DEFAULT_SFX_MODEL).trim() || DEFAULT_SFX_MODEL;
  const outputFormat = String(params.output_format || DEFAULT_OUTPUT_FORMAT).trim() || DEFAULT_OUTPUT_FORMAT;

  const requestOpts = {
    text: prompt,
    modelId,
    outputFormat,
  };

  if (params.duration_seconds !== undefined && params.duration_seconds !== null) {
    requestOpts.durationSeconds = Number(params.duration_seconds);
  }
  if (params.prompt_influence !== undefined && params.prompt_influence !== null) {
    requestOpts.promptInfluence = Number(params.prompt_influence);
  }
  if (params.loop !== undefined && params.loop !== null) {
    requestOpts.loop = Boolean(params.loop);
  }

  const client = await createElevenLabsClient();
  const audio = await client.textToSoundEffects.convert(requestOpts);
  const bytes = await writeAudioStreamToFile(audio, outPath);

  return {
    ok: true,
    provider: "ElevenLabs",
    path: path.resolve(outPath),
    bytes,
    prompt,
    model_id: modelId,
    output_format: outputFormat,
    duration_seconds: requestOpts.durationSeconds ?? null,
    prompt_influence: requestOpts.promptInfluence ?? null,
    loop: Boolean(requestOpts.loop),
  };
}

async function readStdinJson() {
  if (process.stdin.isTTY) return {};
  const chunks = [];
  for await (const chunk of process.stdin) {
    chunks.push(chunk);
  }
  const raw = Buffer.concat(chunks).toString("utf8").trim();
  if (!raw) return {};
  return JSON.parse(raw);
}

async function main() {
  const cmd = (process.argv[2] || "").trim().toLowerCase();
  const payload = await readStdinJson();

  let result;
  if (cmd === "status") {
    result = await getStatus();
  } else if (cmd === "voices") {
    result = await listVoices(payload);
  } else if (cmd === "tts") {
    result = await generateVoiceover(payload);
  } else if (cmd === "sfx") {
    result = await generateSfx(payload);
  } else {
    throw new Error(`Unknown command "${cmd}". Expected one of: status, voices, tts, sfx`);
  }

  process.stdout.write(`${JSON.stringify(result)}\n`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === __filename) {
  main().catch((err) => {
    const message = sanitizeText(err?.message || String(err));
    const statusCode = Number.isInteger(err?.statusCode) ? err.statusCode : undefined;
    process.stderr.write(`${JSON.stringify({ ok: false, error: message, ...(statusCode ? { status_code: statusCode } : {}) })}\n`);
    process.exit(1);
  });
}
