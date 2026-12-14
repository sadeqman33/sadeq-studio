// Native macOS Apple Vision Arabic+English on-screen text OCR CLI for Sadeq Studio.
// Compiles cleanly with `swiftc -O vision_ocr.swift -o vision_ocr` (0 warnings) using ONLY
// Apple system frameworks (Vision, CoreGraphics, ImageIO, Foundation) — zero extra downloads.
// Input image files are opened strictly read-only.

import CoreGraphics
import Foundation
import ImageIO
import Vision

struct FrameSpec {
    let path: String
    let timestamp: Double?
}

struct CLIOptions {
    var frames: [FrameSpec] = []
    var manifestPath: String? = nil
    var outputPath: String? = nil
    var languages: [String] = ["ar-SA", "en-US"]
    var level: String = "accurate"
    var usesLanguageCorrection: Bool = true
    var minHeight: Float = 0.01
    var minConfidence: Float = 0.0
}

enum OCRError: Error, CustomStringConvertible {
    case usage(String)
    case invalidInput(String)
    case processingFailed(String)

    var description: String {
        switch self {
        case .usage(let msg): return "Usage error: \(msg)"
        case .invalidInput(let msg): return "Input error: \(msg)"
        case .processingFailed(let msg): return "Processing error: \(msg)"
        }
    }
}

func printUsage() {
    let usage = """
    Usage: vision_ocr --frames <img1.png,img2.png,...> [options]
           vision_ocr --manifest <manifest.json> [options]
      --frames <csv>               Comma-separated list of image paths (read-only)
      --manifest <json_path>       JSON manifest: [path, ...] or [{"path": ..., "timestamp": ...}]
                                   or {"frames": [...]}
      --output <json_path>         Optional JSON output file (also prints JSON to stdout if omitted)
      --languages <csv>            Recognition languages (default: ar-SA,en-US)
      --level <accurate|fast>      Vision recognition level (default: accurate)
      --no-language-correction     Disable Vision language correction (default: enabled)
      --min-height <0.01>          Minimum normalized text height in [0, 1] (default: 0.01)
      --min-confidence <0.0>       Minimum confidence filter in [0, 1] (default: 0.0)
    """
    FileHandle.standardError.write(Data((usage + "\n").utf8))
}

func parseArgs(_ argv: [String]) throws -> CLIOptions {
    var opts = CLIOptions()
    var i = 1
    while i < argv.count {
        let flag = argv[i]
        if flag == "--help" || flag == "-h" {
            printUsage()
            exit(0)
        }
        if flag == "--no-language-correction" {
            opts.usesLanguageCorrection = false
            i += 1
            continue
        }
        guard i + 1 < argv.count else {
            throw OCRError.usage("Missing value for flag \(flag)")
        }
        let val = argv[i + 1]
        i += 2
        switch flag {
        case "--frames":
            let parts = val
                .split(separator: ",", omittingEmptySubsequences: true)
                .map { String($0).trimmingCharacters(in: .whitespacesAndNewlines) }
                .filter { !$0.isEmpty }
            for p in parts {
                opts.frames.append(FrameSpec(path: p, timestamp: nil))
            }
        case "--manifest":
            opts.manifestPath = val
        case "--output":
            opts.outputPath = val
        case "--languages":
            let langs = val
                .split(separator: ",", omittingEmptySubsequences: true)
                .map { String($0).trimmingCharacters(in: .whitespacesAndNewlines) }
                .filter { !$0.isEmpty }
            guard !langs.isEmpty else {
                throw OCRError.usage("--languages must contain at least one language tag")
            }
            opts.languages = langs
        case "--level":
            let lvl = val.lowercased()
            guard lvl == "accurate" || lvl == "fast" else {
                throw OCRError.usage("Invalid --level value (expected accurate|fast): \(val)")
            }
            opts.level = lvl
        case "--min-height":
            guard let v = Float(val), v.isFinite, v >= 0.0, v <= 1.0 else {
                throw OCRError.usage("Invalid --min-height value: \(val)")
            }
            opts.minHeight = v
        case "--min-confidence":
            guard let v = Float(val), v.isFinite, v >= 0.0, v <= 1.0 else {
                throw OCRError.usage("Invalid --min-confidence value: \(val)")
            }
            opts.minConfidence = v
        default:
            throw OCRError.usage("Unknown flag: \(flag)")
        }
    }

    if let manifestPath = opts.manifestPath, !manifestPath.isEmpty {
        let loaded = try loadManifest(path: manifestPath)
        opts.frames.append(contentsOf: loaded)
    }

    if opts.frames.isEmpty {
        throw OCRError.usage("Provide at least one frame via --frames or --manifest")
    }
    return opts
}

func parseManifestItems(_ array: [Any]) throws -> [FrameSpec] {
    var specs: [FrameSpec] = []
    specs.reserveCapacity(array.count)
    for item in array {
        if let pathStr = item as? String {
            let trimmed = pathStr.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty {
                specs.append(FrameSpec(path: trimmed, timestamp: nil))
            }
        } else if let obj = item as? [String: Any] {
            guard let pathStr = (obj["path"] as? String) ?? (obj["frame_path"] as? String),
                  !pathStr.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
                throw OCRError.invalidInput("Manifest entry missing non-empty 'path'")
            }
            var ts: Double? = nil
            if let num = obj["timestamp"] as? NSNumber {
                let d = num.doubleValue
                if d.isFinite {
                    ts = d
                }
            }
            specs.append(FrameSpec(path: pathStr, timestamp: ts))
        } else {
            throw OCRError.invalidInput("Unsupported manifest entry type")
        }
    }
    return specs
}

func loadManifest(path: String) throws -> [FrameSpec] {
    let url = URL(fileURLWithPath: path)
    guard FileManager.default.isReadableFile(atPath: url.path) else {
        throw OCRError.invalidInput("Manifest is not readable: \(path)")
    }
    let data = try Data(contentsOf: url)
    let raw = try JSONSerialization.jsonObject(with: data, options: [])
    if let arr = raw as? [Any] {
        return try parseManifestItems(arr)
    }
    if let dict = raw as? [String: Any], let arr = dict["frames"] as? [Any] {
        return try parseManifestItems(arr)
    }
    throw OCRError.invalidInput("Manifest JSON must be a list of frames or an object with 'frames'")
}

func clamp01(_ v: Double) -> Double {
    return min(max(v, 0.0), 1.0)
}

func round4(_ v: Double) -> Double {
    return (v * 10000.0).rounded() / 10000.0
}

func round2(_ v: Double) -> Double {
    return (v * 100.0).rounded() / 100.0
}

func isArabicScalar(_ scalar: UnicodeScalar) -> Bool {
    let v = scalar.value
    return (0x0600...0x06FF).contains(v)
        || (0x0750...0x077F).contains(v)
        || (0x0870...0x08FF).contains(v)
        || (0xFB50...0xFDFF).contains(v)
        || (0xFE70...0xFEFF).contains(v)
}

func isLatinLetterScalar(_ scalar: UnicodeScalar) -> Bool {
    let v = scalar.value
    return (0x0041...0x005A).contains(v)
        || (0x0061...0x007A).contains(v)
        || (0x00C0...0x024F).contains(v)
}

func classifyScript(_ text: String) -> String {
    var arabicLetters = 0
    var latinLetters = 0
    for scalar in text.unicodeScalars {
        if isArabicScalar(scalar) {
            // Exclude Arabic-Indic punctuation/diacritics from skewing counts; letters & Arabic-Indic digits count.
            let v = scalar.value
            let isDiacritic = (0x064B...0x065F).contains(v) || v == 0x0640 || v == 0x0670
            if !isDiacritic {
                arabicLetters += 1
            }
        } else if isLatinLetterScalar(scalar) {
            latinLetters += 1
        }
    }
    if arabicLetters > 0 && latinLetters > 0 {
        return "mixed_bidi"
    }
    if arabicLetters > 0 {
        return "arabic"
    }
    return "latin"
}

func classifyZone(centerX: Double, centerY: Double, width: Double) -> String {
    if (centerX < 0.22 || centerX > 0.78) && width < 0.45 {
        return "side"
    }
    if centerY < 0.44 {
        return "upper_depth"
    }
    if centerY <= 0.75 {
        return "chest_caption"
    }
    return "lower_third"
}

func loadCGImage(from path: String) throws -> (CGImage, CGImagePropertyOrientation, Int, Int) {
    let url = URL(fileURLWithPath: path)
    guard FileManager.default.isReadableFile(atPath: url.path) else {
        throw OCRError.invalidInput("Frame image is not readable: \(path)")
    }
    guard let src = CGImageSourceCreateWithURL(url as CFURL, nil) else {
        throw OCRError.invalidInput("Could not open image source: \(path)")
    }
    guard let cgImage = CGImageSourceCreateImageAtIndex(src, 0, nil) else {
        throw OCRError.invalidInput("Could not decode image: \(path)")
    }

    var orientation: CGImagePropertyOrientation = .up
    if let props = CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [CFString: Any],
       let rawOrient = props[kCGImagePropertyOrientation] as? UInt32,
       let parsed = CGImagePropertyOrientation(rawValue: rawOrient) {
        orientation = parsed
    }

    let rawW = cgImage.width
    let rawH = cgImage.height
    switch orientation {
    case .left, .leftMirrored, .right, .rightMirrored:
        return (cgImage, orientation, rawH, rawW)
    default:
        return (cgImage, orientation, rawW, rawH)
    }
}

func runOCR(_ opts: CLIOptions) throws {
    let wallStart = Date()

    let request = VNRecognizeTextRequest()
    request.recognitionLevel = (opts.level == "fast") ? .fast : .accurate
    request.recognitionLanguages = opts.languages
    request.usesLanguageCorrection = opts.usesLanguageCorrection
    if #available(macOS 13.0, *) {
        request.automaticallyDetectsLanguage = true
    }
    request.minimumTextHeight = opts.minHeight

    var frameResults: [[String: Any]] = []
    frameResults.reserveCapacity(opts.frames.count)
    var totalBoxes = 0

    for (idx, spec) in opts.frames.enumerated() {
        try autoreleasepool {
            let (cgImage, orientation, dispW, dispH) = try loadCGImage(from: spec.path)
            let handler = VNImageRequestHandler(
                cgImage: cgImage,
                orientation: orientation,
                options: [:]
            )
            try handler.perform([request])

            let observations = request.results ?? []
            var boxes: [[String: Any]] = []
            boxes.reserveCapacity(observations.count)

            for obs in observations {
                guard let top = obs.topCandidates(1).first else { continue }
                let text = top.string.trimmingCharacters(in: .whitespacesAndNewlines)
                if text.isEmpty { continue }
                let conf = Double(top.confidence)
                if Float(conf) < opts.minConfidence { continue }

                // Vision boundingBox uses bottom-left normalized origin; convert cleanly to top-left origin.
                let bb = obs.boundingBox
                let x = clamp01(Double(bb.minX))
                let y = clamp01(1.0 - Double(bb.maxY))
                let w = clamp01(min(Double(bb.width), 1.0 - x))
                let h = clamp01(min(Double(bb.height), 1.0 - y))
                if w <= 0.0 || h <= 0.0 { continue }

                let cx = clamp01(x + w * 0.5)
                let cy = clamp01(y + h * 0.5)
                let heightPct = h * 100.0
                let zone = classifyZone(centerX: cx, centerY: cy, width: w)
                let script = classifyScript(text)

                boxes.append([
                    "text": text,
                    "confidence": round4(conf),
                    "x": round4(x),
                    "y": round4(y),
                    "w": round4(w),
                    "h": round4(h),
                    "center_x": round4(cx),
                    "center_y": round4(cy),
                    "height_pct": round2(heightPct),
                    "zone": zone,
                    "script": script,
                ])
            }

            // Order top-to-bottom, then right-to-left or left-to-right naturally by y then x.
            boxes.sort { lhs, rhs in
                let ly = (lhs["y"] as? Double) ?? 0.0
                let ry = (rhs["y"] as? Double) ?? 0.0
                if abs(ly - ry) > 0.02 {
                    return ly < ry
                }
                let lx = (lhs["x"] as? Double) ?? 0.0
                let rx = (rhs["x"] as? Double) ?? 0.0
                return lx < rx
            }

            totalBoxes += boxes.count

            var entry: [String: Any] = [
                "index": idx,
                "frame_path": spec.path,
                "width": dispW,
                "height": dispH,
                "boxes": boxes,
            ]
            if let ts = spec.timestamp {
                entry["timestamp"] = round4(ts)
            }
            frameResults.append(entry)
        }
    }

    let elapsed = Date().timeIntervalSince(wallStart)
    let payload: [String: Any] = [
        "ok": true,
        "engine": "apple_vision",
        "level": opts.level,
        "languages": opts.languages,
        "frame_count": frameResults.count,
        "total_boxes": totalBoxes,
        "elapsed_sec": (elapsed * 1000.0).rounded() / 1000.0,
        "frames": frameResults,
    ]

    let jsonData = try JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys])
    if let outPath = opts.outputPath, !outPath.isEmpty {
        let outURL = URL(fileURLWithPath: outPath)
        try FileManager.default.createDirectory(
            at: outURL.deletingLastPathComponent(),
            withIntermediateDirectories: true
        )
        try jsonData.write(to: outURL, options: .atomic)
    } else if let jsonStr = String(data: jsonData, encoding: .utf8) {
        print(jsonStr)
    }
}

do {
    let options = try parseArgs(CommandLine.arguments)
    try runOCR(options)
} catch {
    let msg = "\(error)\n"
    FileHandle.standardError.write(Data(msg.utf8))
    exit(1)
}
