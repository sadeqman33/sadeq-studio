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
export const DEFAULT_MUSIC_MODEL = "music_v2_5";
export const DEFAULT_OUTPUT_FORMAT = "mp3_44100_128";
export const DEFAULT_SFX_HQ_OUTPUT_FORMAT = "wav_48000";
export const DEFAULT_MUSIC_OUTPUT_FORMAT = "mp3_48000_192";
export const HOSTED_MCP_URL = "https://api.us.elevenlabs.io/v1/mcp";

export const SUPPORTED_SFX_OUTPUT_FORMATS = [
  "wav_48000",
  "wav_44100",
  "pcm_48000",
  "pcm_44100",
  "mp3_44100_192",
  "mp3_44100_128",
  "opus_48000_192",
  "opus_48000_128",
];

export const SUPPORTED_MUSIC_OUTPUT_FORMATS = [
  "auto",
  "mp3_48000_320",
  "mp3_48000_240",
  "mp3_48000_192",
  "mp3_48000_128",
  "mp3_44100_192",
  "mp3_44100_128",
  "pcm_48000",
  "pcm_44100",
  "opus_48000_192",
  "opus_48000_128",
];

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

function buildPcmWavHeader(dataByteLength, sampleRate, channels = 2, bitsPerSample = 16) {
  const header = Buffer.alloc(44);
  const blockAlign = channels * (bitsPerSample / 8);
  const byteRate = sampleRate * blockAlign;
  header.write("RIFF", 0, "ascii");
  header.writeUInt32LE(36 + dataByteLength, 4);
  header.write("WAVE", 8, "ascii");
  header.write("fmt ", 12, "ascii");
  header.writeUInt32LE(16, 16); // PCM fmt chunk size
  header.writeUInt16LE(1, 20); // AudioFormat = 1 (PCM)
  header.writeUInt16LE(channels, 22);
  header.writeUInt32LE(sampleRate, 24);
  header.writeUInt32LE(byteRate, 28);
  header.writeUInt16LE(blockAlign, 32);
  header.writeUInt16LE(bitsPerSample, 34);
  header.write("data", 36, "ascii");
  header.writeUInt32LE(dataByteLength, 40);
  return header;
}

function parsePcmSampleRate(outputFormat) {
  const m = /^pcm_(\d{4,6})$/.exec(String(outputFormat || "").trim().toLowerCase());
  return m ? Number(m[1]) : null;
}

async function collectAudioBuffer(audioStream) {
  if (Buffer.isBuffer(audioStream)) return audioStream;
  if (audioStream instanceof Uint8Array) return Buffer.from(audioStream);
  const chunks = [];
  if (audioStream && typeof audioStream.getReader === "function") {
    const reader = audioStream.getReader();
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (value && value.length) chunks.push(Buffer.from(value));
    }
    return Buffer.concat(chunks);
  }
  if (audioStream && typeof audioStream[Symbol.asyncIterator] === "function") {
    for await (const chunk of audioStream) {
      if (chunk && chunk.length) chunks.push(Buffer.from(chunk));
    }
    return Buffer.concat(chunks);
  }
  throw new Error("Unexpected audio stream type returned by ElevenLabs SDK");
}

async function writeAudioStreamToFile(audioStream, outPath, { outputFormat = "", pcmChannels = 2 } = {}) {
  const target = path.resolve(outPath);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  const tmpPath = `${target}.${process.pid}.${Date.now()}.tmp`;

  try {
    const pcmRate = parsePcmSampleRate(outputFormat);
    const shouldWrapPcm = Boolean(pcmRate && target.toLowerCase().endsWith(".wav"));

    if (shouldWrapPcm) {
      const rawBuf = await collectAudioBuffer(audioStream);
      if (!rawBuf.length) {
        throw new Error("ElevenLabs returned an empty audio stream");
      }
      const alreadyWav = rawBuf.length >= 12 && rawBuf.slice(0, 4).toString("ascii") === "RIFF";
      if (alreadyWav) {
        fs.writeFileSync(tmpPath, rawBuf);
      } else {
        const header = buildPcmWavHeader(rawBuf.length, pcmRate, pcmChannels, 16);
        fs.writeFileSync(tmpPath, Buffer.concat([header, rawBuf]));
      }
    } else if (audioStream instanceof Uint8Array || Buffer.isBuffer(audioStream)) {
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
  let musicSupported = false;
  let sdkError = null;
  try {
    const mod = await getSdkModule();
    sdkAvailable = typeof mod?.ElevenLabsClient === "function";
    if (sdkAvailable) {
      const desc = Object.getOwnPropertyDescriptor(mod.ElevenLabsClient.prototype, "music");
      musicSupported = Boolean(desc && typeof desc.get === "function");
    }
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
    music_supported: musicSupported,
    sdk_package: meta.name,
    sdk_version: meta.version,
    default_voice_id: DEFAULT_VOICE_ID,
    default_tts_model: DEFAULT_TTS_MODEL,
    default_sfx_model: DEFAULT_SFX_MODEL,
    default_music_model: DEFAULT_MUSIC_MODEL,
    default_output_format: DEFAULT_OUTPUT_FORMAT,
    default_sfx_hq_format: DEFAULT_SFX_HQ_OUTPUT_FORMAT,
    default_music_output_format: DEFAULT_MUSIC_OUTPUT_FORMAT,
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
  const bytes = await writeAudioStreamToFile(audio, outPath, { outputFormat, pcmChannels: 1 });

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

function isFormatTierError(err) {
  const status = err?.statusCode;
  if (status === 402 || status === 403 || status === 422) {
    const msg = String(err?.message || "").toLowerCase();
    return (
      msg.includes("output_format") ||
      msg.includes("format") ||
      msg.includes("tier") ||
      msg.includes("subscription") ||
      msg.includes("plan") ||
      msg.includes("pcm") ||
      msg.includes("wav") ||
      msg.includes("192")
    );
  }
  return false;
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
  const requestedFormat = String(params.output_format || DEFAULT_OUTPUT_FORMAT).trim() || DEFAULT_OUTPUT_FORMAT;
  const allowFallback = Boolean(params.allow_format_fallback);

  const candidateFormats = [requestedFormat];
  if (allowFallback) {
    for (const fb of ["mp3_44100_192", "mp3_44100_128"]) {
      if (!candidateFormats.includes(fb)) candidateFormats.push(fb);
    }
  }

  const baseOpts = {
    text: prompt,
    modelId,
  };

  if (params.duration_seconds !== undefined && params.duration_seconds !== null) {
    baseOpts.durationSeconds = Number(params.duration_seconds);
  }
  if (params.prompt_influence !== undefined && params.prompt_influence !== null) {
    baseOpts.promptInfluence = Number(params.prompt_influence);
  }
  if (params.loop !== undefined && params.loop !== null) {
    baseOpts.loop = Boolean(params.loop);
  }

  const client = await createElevenLabsClient();
  let audio = null;
  let actualFormat = requestedFormat;
  let lastErr = null;

  for (let i = 0; i < candidateFormats.length; i += 1) {
    const fmt = candidateFormats[i];
    try {
      audio = await client.textToSoundEffects.convert({ ...baseOpts, outputFormat: fmt });
      actualFormat = fmt;
      lastErr = null;
      break;
    } catch (err) {
      lastErr = err;
      if (i + 1 < candidateFormats.length && isFormatTierError(err)) {
        continue;
      }
      throw err;
    }
  }
  if (lastErr) throw lastErr;

  const bytes = await writeAudioStreamToFile(audio, outPath, { outputFormat: actualFormat, pcmChannels: 2 });

  return {
    ok: true,
    provider: "ElevenLabs",
    path: path.resolve(outPath),
    bytes,
    prompt,
    model_id: modelId,
    output_format: actualFormat,
    requested_output_format: requestedFormat,
    duration_seconds: baseOpts.durationSeconds ?? null,
    prompt_influence: baseOpts.promptInfluence ?? null,
    loop: Boolean(baseOpts.loop),
  };
}

export async function generateMusic(params) {
  const prompt = typeof params?.prompt === "string" ? params.prompt.trim() : "";
  const compositionPlan = params?.composition_plan && typeof params.composition_plan === "object"
    ? params.composition_plan
    : null;

  if (!prompt && !compositionPlan) {
    throw new Error("Either prompt (1..4000 chars) or composition_plan is required");
  }
  if (prompt && compositionPlan) {
    throw new Error("prompt and composition_plan cannot be used together");
  }
  if (prompt && prompt.length > 4000) {
    throw new Error("prompt must be 1..4000 characters");
  }

  const outPath = typeof params?.out_path === "string" ? params.out_path.trim() : "";
  if (!outPath) {
    throw new Error("out_path is required");
  }

  const modelId = String(params.model_id || DEFAULT_MUSIC_MODEL).trim() || DEFAULT_MUSIC_MODEL;
  const requestedFormat = String(params.output_format || DEFAULT_MUSIC_OUTPUT_FORMAT).trim() || DEFAULT_MUSIC_OUTPUT_FORMAT;
  const allowFallback = params.allow_format_fallback !== false;

  const requestOpts = {
    modelId,
  };
  if (prompt) {
    requestOpts.prompt = prompt;
    if (params.music_length_ms !== undefined && params.music_length_ms !== null) {
      requestOpts.musicLengthMs = Math.round(Number(params.music_length_ms));
    }
    if (params.force_instrumental !== undefined && params.force_instrumental !== null) {
      requestOpts.forceInstrumental = Boolean(params.force_instrumental);
    }
  } else {
    requestOpts.compositionPlan = compositionPlan;
    if (params.respect_sections_durations !== undefined && params.respect_sections_durations !== null) {
      requestOpts.respectSectionsDurations = Boolean(params.respect_sections_durations);
    }
  }
  if (params.sign_with_c2pa !== undefined && params.sign_with_c2pa !== null) {
    requestOpts.signWithC2Pa = Boolean(params.sign_with_c2pa);
  }

  const client = await createElevenLabsClient();
  if (!client.music || typeof client.music.compose !== "function") {
    const err = new Error("ElevenLabs SDK does not expose client.music.compose");
    err.musicUnavailable = true;
    throw err;
  }

  const candidateFormats = [requestedFormat];
  if (allowFallback) {
    for (const fb of ["auto", "mp3_44100_192", "mp3_44100_128"]) {
      if (!candidateFormats.includes(fb)) candidateFormats.push(fb);
    }
  }

  let audio = null;
  let actualFormat = requestedFormat;
  let lastErr = null;
  for (let i = 0; i < candidateFormats.length; i += 1) {
    const fmt = candidateFormats[i];
    try {
      audio = await client.music.compose({ ...requestOpts, outputFormat: fmt });
      actualFormat = fmt;
      lastErr = null;
      break;
    } catch (err) {
      lastErr = err;
      if (i + 1 < candidateFormats.length && isFormatTierError(err)) {
        continue;
      }
      const status = err?.statusCode;
      if (status === 401 || status === 402 || status === 403 || status === 404) {
        const wrapped = new Error(
          `ElevenLabs Music API unavailable on current plan/key (HTTP ${status}): ${sanitizeText(err?.message || String(err))}`
        );
        wrapped.statusCode = status;
        wrapped.musicUnavailable = true;
        throw wrapped;
      }
      throw err;
    }
  }
  if (lastErr) throw lastErr;

  const bytes = await writeAudioStreamToFile(audio, outPath, { outputFormat: actualFormat, pcmChannels: 2 });

  return {
    ok: true,
    provider: "ElevenLabs",
    path: path.resolve(outPath),
    bytes,
    prompt: prompt || null,
    model_id: modelId,
    output_format: actualFormat,
    requested_output_format: requestedFormat,
    music_length_ms: requestOpts.musicLengthMs ?? null,
    force_instrumental: Boolean(requestOpts.forceInstrumental),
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
  } else if (cmd === "music") {
    result = await generateMusic(payload);
  } else {
    throw new Error(`Unknown command "${cmd}". Expected one of: status, voices, tts, sfx, music`);
  }

  process.stdout.write(`${JSON.stringify(result)}\n`);
}

if (process.argv[1] && path.resolve(process.argv[1]) === __filename) {
  main().catch((err) => {
    const message = sanitizeText(err?.message || String(err));
    const statusCode = Number.isInteger(err?.statusCode) ? err.statusCode : undefined;
    const musicUnavailable = Boolean(err?.musicUnavailable);
    process.stderr.write(
      `${JSON.stringify({
        ok: false,
        error: message,
        ...(statusCode ? { status_code: statusCode } : {}),
        ...(musicUnavailable ? { music_unavailable: true } : {}),
      })}\n`
    );
    process.exit(1);
  });
}
