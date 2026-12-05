// Native macOS Apple Vision 1080p/4K alpha-matte subject cutout engine for Sadeq Studio.
// Compiles cleanly with `swiftc -O vision_cutout.swift -o vision_cutout` using only Apple
// system frameworks (AVFoundation, Vision, CoreImage, CoreVideo, CoreMedia, Foundation).
// Source media is opened strictly read-only; output is written only to --output.

import AVFoundation
import CoreImage
import CoreMedia
import CoreVideo
import Foundation
import Vision

struct CLIOptions {
    var inputPath: String = ""
    var outputPath: String = ""
    var startSec: Double = 0.0
    var endSec: Double? = nil
    var width: Int? = nil
    var height: Int? = nil
    var fps: Double = 30.0
    var emaAlpha: Double = 0.65
    var feather: Double = 1.5
    var quality: String = "accurate"
    var codec: String = "auto"
    var cutThreshold: Double = 0.18
    var decontaminate: Bool = true
    var headBoxOutPath: String? = nil
    var detectHeadOnly: Bool = false
    var sampleFps: Double = 2.0
}

enum CutoutError: Error, CustomStringConvertible {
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
    Usage: vision_cutout --input <path> --output <matte.mp4> [options]
           vision_cutout --input <path> --detect-head-only [--head-box-out <head.json>] [options]
      --input <path>               Source video path (read-only)
      --output <matte.mp4>         Output grayscale alpha matte MP4 path
      --start <sec>                Clip start time in seconds (default: 0)
      --end <sec>                  Clip end time in seconds (default: asset duration)
      --width <w>                  Output matte width (default: upright source width)
      --height <h>                 Output matte height (default: upright source height)
      --fps <fps>                  Output frame rate (default: 30)
      --ema <0.65>                 Temporal EMA alpha in (0, 1] (default: 0.65)
      --feather <1.5>              Gaussian edge feather sigma in px (default: 1.5)
      --quality <accurate|balanced> Vision segmentation quality (default: accurate)
      --codec <auto|h264|hevc>     VideoToolbox codec (default: auto)
      --cut-threshold <0.18>       Mean L1 diff threshold to hard-reset EMA (default: 0.18)
      --decontaminate              Enable hair-edge color decontamination (default: true)
      --no-decontaminate           Disable hair-edge color decontamination
      --head-box-out <json_path>   Write normalized top-left face/head bounding box JSON
      --detect-head-only           Sample clip for face/head bounding box only (no matte MP4)
      --sample-fps <2.0>           Sampling FPS for face/head bounding box (default: 2.0)
    """
    FileHandle.standardError.write(Data((usage + "\n").utf8))
}

func parseBoolToken(_ token: String) -> Bool? {
    switch token.lowercased() {
    case "true", "1", "yes", "on": return true
    case "false", "0", "no", "off": return false
    default: return nil
    }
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
        if flag == "--no-decontaminate" {
            opts.decontaminate = false
            i += 1
            continue
        }
        if flag == "--decontaminate" {
            if i + 1 < argv.count, let parsed = parseBoolToken(argv[i + 1]) {
                opts.decontaminate = parsed
                i += 2
            } else {
                opts.decontaminate = true
                i += 1
            }
            continue
        }
        if flag == "--detect-head-only" {
            opts.detectHeadOnly = true
            i += 1
            continue
        }
        guard i + 1 < argv.count else {
            throw CutoutError.usage("Missing value for flag \(flag)")
        }
        let val = argv[i + 1]
        i += 2
        switch flag {
        case "--input":
            opts.inputPath = val
        case "--output":
            opts.outputPath = val
        case "--head-box-out":
            opts.headBoxOutPath = val
        case "--sample-fps":
            guard let v = Double(val), v.isFinite, v > 0.0, v <= 60.0 else {
                throw CutoutError.usage("Invalid --sample-fps value (must be in (0, 60]): \(val)")
            }
            opts.sampleFps = v
        case "--start":
            guard let v = Double(val), v.isFinite, v >= 0 else {
                throw CutoutError.usage("Invalid --start value: \(val)")
            }
            opts.startSec = v
        case "--end":
            guard let v = Double(val), v.isFinite, v > 0 else {
                throw CutoutError.usage("Invalid --end value: \(val)")
            }
            opts.endSec = v
        case "--width":
            guard let v = Int(val), v >= 2 else {
                throw CutoutError.usage("Invalid --width value: \(val)")
            }
            opts.width = v
        case "--height":
            guard let v = Int(val), v >= 2 else {
                throw CutoutError.usage("Invalid --height value: \(val)")
            }
            opts.height = v
        case "--fps":
            guard let v = Double(val), v.isFinite, v > 0, v <= 240 else {
                throw CutoutError.usage("Invalid --fps value: \(val)")
            }
            opts.fps = v
        case "--ema":
            guard let v = Double(val), v.isFinite, v > 0.0, v <= 1.0 else {
                throw CutoutError.usage("Invalid --ema value (must be in (0, 1]): \(val)")
            }
            opts.emaAlpha = v
        case "--feather":
            guard let v = Double(val), v.isFinite, v >= 0.0, v <= 32.0 else {
                throw CutoutError.usage("Invalid --feather value (must be in [0, 32]): \(val)")
            }
            opts.feather = v
        case "--quality":
            let q = val.lowercased()
            guard q == "accurate" || q == "balanced" || q == "fast" else {
                throw CutoutError.usage("Invalid --quality value (expected accurate|balanced): \(val)")
            }
            opts.quality = q
        case "--codec":
            let c = val.lowercased()
            guard c == "auto" || c == "h264" || c == "hevc" else {
                throw CutoutError.usage("Invalid --codec value (expected auto|h264|hevc): \(val)")
            }
            opts.codec = c
        case "--cut-threshold":
            guard let v = Double(val), v.isFinite, v > 0.0, v <= 1.0 else {
                throw CutoutError.usage("Invalid --cut-threshold value: \(val)")
            }
            opts.cutThreshold = v
        default:
            throw CutoutError.usage("Unknown flag: \(flag)")
        }
    }
    if opts.inputPath.isEmpty {
        throw CutoutError.usage("Missing required --input")
    }
    if !opts.detectHeadOnly && opts.outputPath.isEmpty {
        throw CutoutError.usage("Missing required --output")
    }
    return opts
}

func makeEven(_ value: Double) -> Int {
    let rounded = max(2, Int(value.rounded()))
    return (rounded % 2 == 0) ? rounded : (rounded + 1)
}

func makeFrameDuration(fps: Double) -> CMTime {
    // Use exact standard rational frame durations when matching broadcast/cinema rates.
    if abs(fps - 23.976) < 0.01 {
        return CMTime(value: 1001, timescale: 24000)
    }
    if abs(fps - 29.97) < 0.01 {
        return CMTime(value: 1001, timescale: 30000)
    }
    if abs(fps - 59.94) < 0.01 {
        return CMTime(value: 1001, timescale: 60000)
    }
    let nearestInt = fps.rounded()
    if abs(fps - nearestInt) < 1e-4 && nearestInt >= 1 && nearestInt <= 240 {
        return CMTime(value: 1, timescale: CMTimeScale(nearestInt))
    }
    let scale = max(1000, CMTimeScale((fps * 1000.0).rounded()))
    return CMTime(value: 1000, timescale: scale)
}

func buildVideoComposition(
    track: AVAssetTrack,
    duration: CMTime,
    renderSize: CGSize,
    frameDuration: CMTime,
    transform: CGAffineTransform
) -> AVVideoComposition {
    let timeRange = CMTimeRange(start: .zero, duration: duration)
    if #available(macOS 26.0, *) {
        var layerCfg = AVVideoCompositionLayerInstruction.Configuration(assetTrack: track)
        layerCfg.setTransform(transform, at: .zero)
        let layerInst = AVVideoCompositionLayerInstruction(configuration: layerCfg)

        var instCfg = AVVideoCompositionInstruction.Configuration()
        instCfg.timeRange = timeRange
        instCfg.layerInstructions = [layerInst]
        let inst = AVVideoCompositionInstruction(configuration: instCfg)

        var compCfg = AVVideoComposition.Configuration()
        compCfg.renderSize = renderSize
        compCfg.frameDuration = frameDuration
        compCfg.instructions = [inst]
        return AVVideoComposition(configuration: compCfg)
    } else {
        let videoComposition = AVMutableVideoComposition()
        videoComposition.renderSize = renderSize
        videoComposition.frameDuration = frameDuration

        let instruction = AVMutableVideoCompositionInstruction()
        instruction.timeRange = timeRange
        let layerInstruction = AVMutableVideoCompositionLayerInstruction(assetTrack: track)
        layerInstruction.setTransform(transform, at: .zero)
        instruction.layerInstructions = [layerInstruction]
        videoComposition.instructions = [instruction]
        return videoComposition
    }
}

func makeFloatPixelBuffer(width: Int, height: Int) throws -> CVPixelBuffer {
    var pixelBuffer: CVPixelBuffer?
    let attrs: [String: Any] = [
        kCVPixelBufferCGImageCompatibilityKey as String: false,
        kCVPixelBufferCGBitmapContextCompatibilityKey as String: false,
        kCVPixelBufferIOSurfacePropertiesKey as String: [:],
    ]
    let status = CVPixelBufferCreate(
        kCFAllocatorDefault,
        width,
        height,
        kCVPixelFormatType_OneComponent32Float,
        attrs as CFDictionary,
        &pixelBuffer
    )
    guard status == kCVReturnSuccess, let buffer = pixelBuffer else {
        throw CutoutError.processingFailed("Failed to allocate float matte CVPixelBuffer (\(status))")
    }
    return buffer
}

struct FaceSample {
    let leftX: Double
    let rightX: Double
    let topY: Double
    let bottomY: Double
}

func round4(_ value: Double) -> Double {
    return (value * 10000.0).rounded() / 10000.0
}

func medianDouble(_ values: [Double]) -> Double {
    guard !values.isEmpty else { return 0.0 }
    let sorted = values.sorted()
    let mid = sorted.count / 2
    if sorted.count % 2 == 1 {
        return sorted[mid]
    }
    return (sorted[mid - 1] + sorted[mid]) * 0.5
}

func extractPrimaryFaceSample(from observations: [VNFaceObservation]?) -> FaceSample? {
    guard let list = observations, !list.isEmpty else { return nil }
    guard let best = list.max(by: {
        ($0.boundingBox.width * $0.boundingBox.height) < ($1.boundingBox.width * $1.boundingBox.height)
    }) else { return nil }
    let box = best.boundingBox
    // Vision boundingBox uses normalized bottom-left origin; convert to top-left display coordinates.
    let leftX = min(max(Double(box.minX), 0.0), 1.0)
    let rightX = min(max(Double(box.maxX), 0.0), 1.0)
    let topY = min(max(1.0 - Double(box.maxY), 0.0), 1.0)
    let bottomY = min(max(1.0 - Double(box.minY), 0.0), 1.0)
    guard rightX > leftX, bottomY > topY else { return nil }
    return FaceSample(leftX: leftX, rightX: rightX, topY: topY, bottomY: bottomY)
}

func buildHeadBoxPayload(samples: [FaceSample], sampleCount: Int) -> [String: Any] {
    guard !samples.isEmpty else {
        return [
            "detected": false,
            "cx": 0.5,
            "cy": 0.35,
            "width": 0.0,
            "height": 0.0,
            "left_x": 0.5,
            "right_x": 0.5,
            "top_y": 0.35,
            "bottom_y": 0.35,
            "sample_count": sampleCount,
            "detected_count": 0,
        ]
    }
    let leftX = min(max(medianDouble(samples.map { $0.leftX }), 0.0), 1.0)
    let rightX = min(max(medianDouble(samples.map { $0.rightX }), leftX), 1.0)
    let topY = min(max(medianDouble(samples.map { $0.topY }), 0.0), 1.0)
    let bottomY = min(max(medianDouble(samples.map { $0.bottomY }), topY), 1.0)
    let w = max(0.0, rightX - leftX)
    let h = max(0.0, bottomY - topY)
    let cx = (leftX + rightX) * 0.5
    let cy = (topY + bottomY) * 0.5
    return [
        "detected": true,
        "cx": round4(cx),
        "cy": round4(cy),
        "width": round4(w),
        "height": round4(h),
        "left_x": round4(leftX),
        "right_x": round4(rightX),
        "top_y": round4(topY),
        "bottom_y": round4(bottomY),
        "sample_count": sampleCount,
        "detected_count": samples.count,
    ]
}

func writeHeadBoxJSON(_ payload: [String: Any], to path: String) throws {
    let url = URL(fileURLWithPath: path)
    let dir = url.deletingLastPathComponent()
    try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    let data = try JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys])
    try data.write(to: url, options: .atomic)
}

func decontaminateHairBorder(
    emaBuffer: CVPixelBuffer,
    sourceBuffer: CVPixelBuffer,
    outBuffer: CVPixelBuffer,
    scratch: inout [Float]
) {
    // Foreground-color-preserving border cleanup on semi-transparent hair pixels (0.05 < m < 0.92).
    // Suppresses background-wall color halos while preserving foreground-matched hair strands,
    // without mutating the temporal EMA state buffer.
    let mw = CVPixelBufferGetWidth(emaBuffer)
    let mh = CVPixelBufferGetHeight(emaBuffer)
    let inW = CVPixelBufferGetWidth(sourceBuffer)
    let inH = CVPixelBufferGetHeight(sourceBuffer)
    guard mw > 0, mh > 0, inW > 0, inH > 0 else { return }

    let total = mw * mh
    if scratch.count != total {
        scratch = [Float](repeating: 0.0, count: total)
    }

    CVPixelBufferLockBaseAddress(emaBuffer, .readOnly)
    defer { CVPixelBufferUnlockBaseAddress(emaBuffer, .readOnly) }
    CVPixelBufferLockBaseAddress(sourceBuffer, .readOnly)
    defer { CVPixelBufferUnlockBaseAddress(sourceBuffer, .readOnly) }
    CVPixelBufferLockBaseAddress(outBuffer, [])
    defer { CVPixelBufferUnlockBaseAddress(outBuffer, []) }

    guard let emaBase = CVPixelBufferGetBaseAddress(emaBuffer),
          let srcBase = CVPixelBufferGetBaseAddress(sourceBuffer),
          let outBase = CVPixelBufferGetBaseAddress(outBuffer) else {
        return
    }

    let emaBPR = CVPixelBufferGetBytesPerRow(emaBuffer)
    let srcBPR = CVPixelBufferGetBytesPerRow(sourceBuffer)
    let outBPR = CVPixelBufferGetBytesPerRow(outBuffer)
    let srcPtr = srcBase.assumingMemoryBound(to: UInt8.self)

    for y in 0..<mh {
        let rowEma = emaBase.advanced(by: y * emaBPR).assumingMemoryBound(to: Float.self)
        let baseIdx = y * mw
        for x in 0..<mw {
            scratch[baseIdx + x] = rowEma[x]
        }
    }

    let radius = 2
    let invNorm: Float = 1.0 / (3.0 * 255.0)
    let invSpan: Float = 1.0 / 0.87

    for y in 0..<mh {
        let rowOut = outBase.advanced(by: y * outBPR).assumingMemoryBound(to: Float.self)
        let rowOffset = y * mw
        let iy = min(inH - 1, (y * inH) / mh)
        let srcRow = srcPtr.advanced(by: iy * srcBPR)

        for x in 0..<mw {
            let m0 = scratch[rowOffset + x]
            if m0 <= 0.05 || m0 >= 0.92 {
                rowOut[x] = m0
                continue
            }

            let ix = min(inW - 1, (x * inW) / mw)
            let pOff = ix * 4
            let pb = Float(srcRow[pOff])
            let pg = Float(srcRow[pOff + 1])
            let pr = Float(srcRow[pOff + 2])

            var fgR: Float = 0, fgG: Float = 0, fgB: Float = 0
            var bgR: Float = 0, bgG: Float = 0, bgB: Float = 0
            var fgCount = 0
            var bgCount = 0

            let y0 = max(0, y - radius)
            let y1 = min(mh - 1, y + radius)
            let x0 = max(0, x - radius)
            let x1 = min(mw - 1, x + radius)

            for ny in y0...y1 {
                let nRowIdx = ny * mw
                let niy = min(inH - 1, (ny * inH) / mh)
                let nSrcRow = srcPtr.advanced(by: niy * srcBPR)
                for nx in x0...x1 {
                    let nm = scratch[nRowIdx + nx]
                    if nm >= 0.92 {
                        let nix = min(inW - 1, (nx * inW) / mw)
                        let nOff = nix * 4
                        fgB += Float(nSrcRow[nOff])
                        fgG += Float(nSrcRow[nOff + 1])
                        fgR += Float(nSrcRow[nOff + 2])
                        fgCount += 1
                    } else if nm <= 0.05 {
                        let nix = min(inW - 1, (nx * inW) / mw)
                        let nOff = nix * 4
                        bgB += Float(nSrcRow[nOff])
                        bgG += Float(nSrcRow[nOff + 1])
                        bgR += Float(nSrcRow[nOff + 2])
                        bgCount += 1
                    }
                }
            }

            var m = m0
            if fgCount > 0 && bgCount > 0 {
                let invFg = 1.0 / Float(fgCount)
                let invBg = 1.0 / Float(bgCount)
                let fR = fgR * invFg, fG = fgG * invFg, fB = fgB * invFg
                let bR = bgR * invBg, bG = bgG * invBg, bB = bgB * invBg

                let wallContrast = (abs(fR - bR) + abs(fG - bG) + abs(fB - bB)) * invNorm
                if wallContrast > 0.06 {
                    let dFg = (abs(pr - fR) + abs(pg - fG) + abs(pb - fB)) * invNorm
                    let dBg = (abs(pr - bR) + abs(pg - bG) + abs(pb - bB)) * invNorm
                    let fgAffinity = dBg / (dFg + dBg + 1e-4)
                    if fgAffinity < 0.5 {
                        let spillPenalty = (0.5 - fgAffinity) * 2.0 * min(1.0, wallContrast * 2.5)
                        m = m * (1.0 - 0.65 * spillPenalty)
                    } else if fgAffinity > 0.65 && m > 0.35 {
                        m = min(0.95, m + 0.08 * (fgAffinity - 0.65))
                    }
                }
            }

            // Slight S-curve alpha edge contrast refinement across (0.05, 0.92)
            let u = min(max((m - 0.05) * invSpan, 0.0), 1.0)
            let sCurve = u * u * (3.0 - 2.0 * u)
            let refined = 0.05 + 0.87 * (0.72 * u + 0.28 * sCurve)
            rowOut[x] = min(max(refined, 0.0), 1.0)
        }
    }
}

func applyContrastAndFeather(
    matteImage: CIImage,
    sourceWidth: Int,
    sourceHeight: Int,
    targetWidth: Int,
    targetHeight: Int,
    feather: Double,
    decontaminate: Bool = true
) -> CIImage {
    let targetRect = CGRect(x: 0, y: 0, width: targetWidth, height: targetHeight)
    var img = matteImage

    // High-quality edge-clamped GPU scale to target dimensions (zero border bleed).
    if sourceWidth != targetWidth || sourceHeight != targetHeight {
        let sx = CGFloat(targetWidth) / CGFloat(sourceWidth)
        let sy = CGFloat(targetHeight) / CGFloat(sourceHeight)
        img = img
            .clampedToExtent()
            .transformed(by: CGAffineTransform(scaleX: sx, y: sy))
            .cropped(to: targetRect)
    }

    // Morphological edge cleanup when decontamination is enabled: gently tightens the
    // outer 1px background-contaminated fringe while preserving pure 0.0/1.0 core pixels.
    if decontaminate {
        let eroded = img
            .clampedToExtent()
            .applyingFilter("CIMorphologyMinimum", parameters: [kCIInputRadiusKey: 1.0])
            .cropped(to: targetRect)
        if let dissolve = CIFilter(name: "CIDissolveTransition") {
            dissolve.setValue(img, forKey: kCIInputImageKey)
            dissolve.setValue(eroded, forKey: kCIInputTargetImageKey)
            dissolve.setValue(NSNumber(value: 0.22), forKey: kCIInputTimeKey)
            if let out = dissolve.outputImage {
                img = out.cropped(to: targetRect)
            }
        }
    }

    // Clean contrast tightening: remap [low, high] -> [0.0, 1.0] to eliminate faint
    // background haze and solidify person core while preserving the edge midpoint.
    let low: CGFloat = decontaminate ? 0.14 : 0.12
    let high: CGFloat = decontaminate ? 0.87 : 0.88
    let gain: CGFloat = 1.0 / (high - low)
    let bias: CGFloat = -low * gain

    if let matrix = CIFilter(name: "CIColorMatrix") {
        matrix.setValue(img, forKey: kCIInputImageKey)
        matrix.setValue(CIVector(x: gain, y: 0, z: 0, w: 0), forKey: "inputRVector")
        matrix.setValue(CIVector(x: 0, y: gain, z: 0, w: 0), forKey: "inputGVector")
        matrix.setValue(CIVector(x: 0, y: 0, z: gain, w: 0), forKey: "inputBVector")
        matrix.setValue(CIVector(x: 0, y: 0, z: 0, w: 0), forKey: "inputAVector")
        matrix.setValue(CIVector(x: bias, y: bias, z: bias, w: 1.0), forKey: "inputBiasVector")
        if let out = matrix.outputImage {
            img = out
        }
    }

    if let clamp = CIFilter(name: "CIColorClamp") {
        clamp.setValue(img, forKey: kCIInputImageKey)
        clamp.setValue(CIVector(x: 0, y: 0, z: 0, w: 1), forKey: "inputMinComponents")
        clamp.setValue(CIVector(x: 1, y: 1, z: 1, w: 1), forKey: "inputMaxComponents")
        if let out = clamp.outputImage {
            img = out
        }
    }

    // Gentle optical edge feathering (clampedToExtent prevents dark borders when subject
    // touches the bottom or side edges of the frame).
    if feather > 0.001 {
        img = img
            .clampedToExtent()
            .applyingGaussianBlur(sigma: feather)
            .cropped(to: targetRect)
    } else {
        img = img.cropped(to: targetRect)
    }

    return img
}

func runCutout(_ opts: CLIOptions) async throws {
    let wallStart = Date()
    let inputURL = URL(fileURLWithPath: opts.inputPath)
    guard FileManager.default.isReadableFile(atPath: inputURL.path) else {
        throw CutoutError.invalidInput("Input video is not readable: \(opts.inputPath)")
    }

    let outputURL: URL?
    if !opts.detectHeadOnly {
        let url = URL(fileURLWithPath: opts.outputPath)
        let outputDir = url.deletingLastPathComponent()
        try FileManager.default.createDirectory(at: outputDir, withIntermediateDirectories: true)
        if FileManager.default.fileExists(atPath: url.path) {
            try FileManager.default.removeItem(at: url)
        }
        outputURL = url
    } else {
        outputURL = nil
    }

    let asset = AVURLAsset(
        url: inputURL,
        options: [AVURLAssetPreferPreciseDurationAndTimingKey: true]
    )
    let videoTracks = try await asset.loadTracks(withMediaType: .video)
    guard let videoTrack = videoTracks.first else {
        throw CutoutError.invalidInput("No video track found in \(opts.inputPath)")
    }

    let assetDurationCM = try await asset.load(.duration)
    let trackTimeRange = try await videoTrack.load(.timeRange)
    let naturalSize = try await videoTrack.load(.naturalSize)
    let preferredTransform = try await videoTrack.load(.preferredTransform)

    guard naturalSize.width > 0 && naturalSize.height > 0 else {
        throw CutoutError.invalidInput("Invalid naturalSize \(naturalSize)")
    }

    let assetDurSec = assetDurationCM.seconds
    let trackEndSec = (trackTimeRange.start + trackTimeRange.duration).seconds
    let mediaDurationSec: Double
    if trackEndSec.isFinite && trackEndSec > 0 && assetDurSec.isFinite && assetDurSec > 0 {
        mediaDurationSec = min(assetDurSec, trackEndSec)
    } else if assetDurSec.isFinite && assetDurSec > 0 {
        mediaDurationSec = assetDurSec
    } else if trackEndSec.isFinite && trackEndSec > 0 {
        mediaDurationSec = trackEndSec
    } else {
        throw CutoutError.invalidInput("Could not determine video duration")
    }

    let startSec = opts.startSec
    var endSec = opts.endSec ?? mediaDurationSec
    if endSec > mediaDurationSec && (endSec - mediaDurationSec) <= 0.05 {
        endSec = mediaDurationSec
    }
    guard startSec < mediaDurationSec else {
        throw CutoutError.invalidInput("start (\(startSec)s) >= media duration (\(mediaDurationSec)s)")
    }
    if endSec > mediaDurationSec {
        endSec = mediaDurationSec
    }
    guard endSec > startSec + 1e-4 else {
        throw CutoutError.invalidInput("Invalid range: start=\(startSec)s, end=\(endSec)s")
    }
    let clipDurationSec = endSec - startSec

    // Compute upright display dimensions by applying AVAssetTrack preferredTransform
    // (properly handles iPhone 90/180/270 portrait rotations and mirrored front camera).
    let rawRect = CGRect(origin: .zero, size: naturalSize)
    let transformedRect = rawRect.applying(preferredTransform)
    let displayWidth = max(2.0, Double(abs(transformedRect.width)).rounded())
    let displayHeight = max(2.0, Double(abs(transformedRect.height)).rounded())

    let targetWidth: Int
    let targetHeight: Int
    if let w = opts.width, let h = opts.height {
        targetWidth = makeEven(Double(w))
        targetHeight = makeEven(Double(h))
    } else if let w = opts.width {
        targetWidth = makeEven(Double(w))
        targetHeight = makeEven(Double(targetWidth) * (displayHeight / displayWidth))
    } else if let h = opts.height {
        targetHeight = makeEven(Double(h))
        targetWidth = makeEven(Double(targetHeight) * (displayWidth / displayHeight))
    } else {
        targetWidth = makeEven(displayWidth)
        targetHeight = makeEven(displayHeight)
    }

    // Build trimmed composition starting cleanly at t = 0.
    let composition = AVMutableComposition()
    guard let compTrack = composition.addMutableTrack(
        withMediaType: .video,
        preferredTrackID: kCMPersistentTrackID_Invalid
    ) else {
        throw CutoutError.processingFailed("Failed to create composition video track")
    }

    let startCM = CMTime(seconds: startSec, preferredTimescale: 60000)
    let durationCM = CMTime(seconds: clipDurationSec, preferredTimescale: 60000)
    try compTrack.insertTimeRange(
        CMTimeRange(start: startCM, duration: durationCM),
        of: videoTrack,
        at: .zero
    )

    // Decode into a bounded upright working frame for Vision Neural Engine inference
    // (capped at 1920 long-edge for full cutout, or 960 for fast head-box-only sampling),
    // while still upscaling + feathering + encoding the final matte at full targetWidth x targetHeight!
    let maxInferEdge = opts.detectHeadOnly ? 960.0 : 1920.0
    let targetLongEdge = Double(max(targetWidth, targetHeight))
    let inferScale = (targetLongEdge > maxInferEdge) ? (maxInferEdge / targetLongEdge) : 1.0
    let inferWidth = makeEven(Double(targetWidth) * inferScale)
    let inferHeight = makeEven(Double(targetHeight) * inferScale)

    let originShift = CGAffineTransform(
        translationX: -transformedRect.minX,
        y: -transformedRect.minY
    )
    let displayAspect = displayWidth / displayHeight
    let inferAspect = Double(inferWidth) / Double(inferHeight)
    let sx: CGFloat
    let sy: CGFloat
    let ox: CGFloat
    let oy: CGFloat
    if abs(displayAspect - inferAspect) / max(displayAspect, inferAspect) < 0.01 {
        sx = CGFloat(inferWidth) / CGFloat(displayWidth)
        sy = CGFloat(inferHeight) / CGFloat(displayHeight)
        ox = 0
        oy = 0
    } else {
        let uniform = min(
            CGFloat(inferWidth) / CGFloat(displayWidth),
            CGFloat(inferHeight) / CGFloat(displayHeight)
        )
        sx = uniform
        sy = uniform
        ox = (CGFloat(inferWidth) - CGFloat(displayWidth) * uniform) * 0.5
        oy = (CGFloat(inferHeight) - CGFloat(displayHeight) * uniform) * 0.5
    }

    let finalTransform = preferredTransform
        .concatenating(originShift)
        .concatenating(CGAffineTransform(scaleX: sx, y: sy))
        .concatenating(CGAffineTransform(translationX: ox, y: oy))

    let activeFps = opts.detectHeadOnly ? opts.sampleFps : opts.fps
    let frameDurationCM = makeFrameDuration(fps: activeFps)
    let videoComposition = buildVideoComposition(
        track: compTrack,
        duration: composition.duration,
        renderSize: CGSize(width: inferWidth, height: inferHeight),
        frameDuration: frameDurationCM,
        transform: finalTransform
    )

    // Configure AVAssetReader with VideoCompositionOutput (CFR upright BGRA frames).
    let reader = try AVAssetReader(asset: composition)
    let readerOutputSettings: [String: Any] = [
        kCVPixelBufferPixelFormatTypeKey as String: Int(kCVPixelFormatType_32BGRA),
        kCVPixelBufferIOSurfacePropertiesKey as String: [:],
    ]
    let readerOutput = AVAssetReaderVideoCompositionOutput(
        videoTracks: [compTrack],
        videoSettings: readerOutputSettings
    )
    readerOutput.videoComposition = videoComposition
    readerOutput.alwaysCopiesSampleData = false
    guard reader.canAdd(readerOutput) else {
        throw CutoutError.processingFailed("Cannot attach AVAssetReaderVideoCompositionOutput")
    }
    reader.add(readerOutput)

    // Fast standalone head bounding-box detection path (--detect-head-only).
    if opts.detectHeadOnly {
        guard reader.startReading() else {
            let msg = reader.error?.localizedDescription ?? "unknown reader error"
            throw CutoutError.processingFailed("AVAssetReader failed to start: \(msg)")
        }
        let faceRequest = VNDetectFaceRectanglesRequest()
        var faceSamples: [FaceSample] = []
        var sampledFrames = 0
        let maxSamples = max(1, Int((clipDurationSec * opts.sampleFps).rounded()) + 2)

        while let sampleBuffer = readerOutput.copyNextSampleBuffer() {
            if sampledFrames >= maxSamples {
                break
            }
            try autoreleasepool {
                guard let inputPixelBuffer = CMSampleBufferGetImageBuffer(sampleBuffer) else {
                    return
                }
                let handler = VNImageRequestHandler(
                    cvPixelBuffer: inputPixelBuffer,
                    orientation: .up,
                    options: [:]
                )
                try handler.perform([faceRequest])
                sampledFrames += 1
                if let sample = extractPrimaryFaceSample(from: faceRequest.results) {
                    faceSamples.append(sample)
                }
            }
        }

        if reader.status == .failed {
            let msg = reader.error?.localizedDescription ?? "reader failed"
            throw CutoutError.processingFailed("AVAssetReader error: \(msg)")
        }

        let headPayload = buildHeadBoxPayload(samples: faceSamples, sampleCount: sampledFrames)
        if let headOut = opts.headBoxOutPath, !headOut.isEmpty {
            try writeHeadBoxJSON(headPayload, to: headOut)
        }
        let elapsed = Date().timeIntervalSince(wallStart)
        var summary = headPayload
        summary["ok"] = true
        summary["width"] = targetWidth
        summary["height"] = targetHeight
        summary["sample_fps"] = opts.sampleFps
        summary["elapsed_sec"] = (elapsed * 1000.0).rounded() / 1000.0
        if let jsonData = try? JSONSerialization.data(withJSONObject: summary, options: [.sortedKeys]),
           let jsonStr = String(data: jsonData, encoding: .utf8) {
            print(jsonStr)
        }
        return
    }

    guard let resolvedOutputURL = outputURL else {
        throw CutoutError.usage("Missing required --output")
    }

    // Configure AVAssetWriter (Hardware VideoToolbox H.264/HEVC, BT.709, faststart).
    let writer = try AVAssetWriter(outputURL: resolvedOutputURL, fileType: .mp4)
    writer.shouldOptimizeForNetworkUse = true

    let pixelCount = targetWidth * targetHeight
    let useHEVC = (opts.codec == "hevc") || (opts.codec == "auto" && pixelCount > 1920 * 1080)
    let codecType: AVVideoCodecType = useHEVC ? .hevc : .h264
    let targetBitrate = max(
        4_000_000,
        min(60_000_000, Int(Double(pixelCount) * opts.fps * 0.18))
    )

    var compressionProps: [String: Any] = [
        AVVideoAverageBitRateKey: targetBitrate,
        AVVideoExpectedSourceFrameRateKey: opts.fps,
        AVVideoMaxKeyFrameIntervalKey: max(1, Int(opts.fps.rounded())),
        AVVideoAllowFrameReorderingKey: false,
    ]
    if !useHEVC {
        compressionProps[AVVideoProfileLevelKey] = AVVideoProfileLevelH264HighAutoLevel
    }

    let writerSettings: [String: Any] = [
        AVVideoCodecKey: codecType,
        AVVideoWidthKey: targetWidth,
        AVVideoHeightKey: targetHeight,
        AVVideoColorPropertiesKey: [
            AVVideoColorPrimariesKey: AVVideoColorPrimaries_ITU_R_709_2,
            AVVideoTransferFunctionKey: AVVideoTransferFunction_ITU_R_709_2,
            AVVideoYCbCrMatrixKey: AVVideoYCbCrMatrix_ITU_R_709_2,
        ],
        AVVideoCompressionPropertiesKey: compressionProps,
    ]
    let writerInput = AVAssetWriterInput(mediaType: .video, outputSettings: writerSettings)
    writerInput.expectsMediaDataInRealTime = false

    let adaptorAttrs: [String: Any] = [
        kCVPixelBufferPixelFormatTypeKey as String: Int(kCVPixelFormatType_32BGRA),
        kCVPixelBufferWidthKey as String: targetWidth,
        kCVPixelBufferHeightKey as String: targetHeight,
        kCVPixelBufferIOSurfacePropertiesKey as String: [:],
    ]
    let adaptor = AVAssetWriterInputPixelBufferAdaptor(
        assetWriterInput: writerInput,
        sourcePixelBufferAttributes: adaptorAttrs
    )
    guard writer.canAdd(writerInput) else {
        throw CutoutError.processingFailed("Cannot attach AVAssetWriterInput")
    }
    writer.add(writerInput)

    guard reader.startReading() else {
        let msg = reader.error?.localizedDescription ?? "unknown reader error"
        throw CutoutError.processingFailed("AVAssetReader failed to start: \(msg)")
    }
    guard writer.startWriting() else {
        let msg = writer.error?.localizedDescription ?? "unknown writer error"
        throw CutoutError.processingFailed("AVAssetWriter failed to start: \(msg)")
    }
    writer.startSession(atSourceTime: .zero)

    guard let pixelBufferPool = adaptor.pixelBufferPool else {
        throw CutoutError.processingFailed("AVAssetWriterInputPixelBufferAdaptor pool is nil")
    }

    // Metal-backed CoreImage context with unmanaged linear pass-through so alpha values
    // never suffer sRGB/Rec.709 gamma bloating.
    let ciContext = CIContext(options: [
        .workingColorSpace: NSNull(),
        .outputColorSpace: NSNull(),
        .useSoftwareRenderer: false,
    ])

    // Reusable Apple Vision Person Segmentation request (runs on Apple Silicon Neural Engine).
    let segRequest = VNGeneratePersonSegmentationRequest()
    switch opts.quality {
    case "balanced":
        segRequest.qualityLevel = .balanced
    case "fast":
        segRequest.qualityLevel = .fast
    default:
        segRequest.qualityLevel = .accurate
    }
    segRequest.outputPixelFormat = kCVPixelFormatType_OneComponent8

    let targetRect = CGRect(x: 0, y: 0, width: targetWidth, height: targetHeight)
    let blackImage = CIImage(color: CIColor(red: 0, green: 0, blue: 0, alpha: 1)).cropped(to: targetRect)

    let emaAlpha = Float(opts.emaAlpha)
    let cutThreshold = Float(opts.cutThreshold)
    var emaWidth = 0
    var emaHeight = 0
    var emaInitialized = false
    var emaFloatBuffer: CVPixelBuffer? = nil
    var deconFloatBuffer: CVPixelBuffer? = nil
    var deconScratch: [Float] = []

    let wantHeadBox = (opts.headBoxOutPath != nil)
    let faceRequest = VNDetectFaceRectanglesRequest()
    let faceStride = Int64(max(1, Int((opts.fps / max(0.25, opts.sampleFps)).rounded())))
    var faceSamples: [FaceSample] = []
    var faceSampleCount = 0

    var frameIndex: Int64 = 0
    var cutResets = 0
    var totalForegroundSum: Double = 0.0
    var lastMaskWidth = 0
    var lastMaskHeight = 0

    let expectedFrames = max(1, Int((clipDurationSec * opts.fps).rounded()))

    while let sampleBuffer = readerOutput.copyNextSampleBuffer() {
        // Guard against trailing extra frame beyond expected duration.
        if frameIndex >= Int64(expectedFrames + 2) {
            break
        }

        try autoreleasepool {
            guard let inputPixelBuffer = CMSampleBufferGetImageBuffer(sampleBuffer) else {
                return
            }

            let handler = VNImageRequestHandler(
                cvPixelBuffer: inputPixelBuffer,
                orientation: .up,
                options: [:]
            )
            let runFaceThisFrame = wantHeadBox && (frameIndex % faceStride == 0)
            if runFaceThisFrame {
                try handler.perform([segRequest, faceRequest])
                faceSampleCount += 1
                if let sample = extractPrimaryFaceSample(from: faceRequest.results) {
                    faceSamples.append(sample)
                }
            } else {
                try handler.perform([segRequest])
            }

            let finalCI: CIImage
            if let maskBuffer = segRequest.results?.first?.pixelBuffer {
                let mw = CVPixelBufferGetWidth(maskBuffer)
                let mh = CVPixelBufferGetHeight(maskBuffer)
                lastMaskWidth = mw
                lastMaskHeight = mh
                let count = mw * mh

                let needReset = (!emaInitialized || emaWidth != mw || emaHeight != mh || emaFloatBuffer == nil)
                if emaWidth != mw || emaHeight != mh || emaFloatBuffer == nil {
                    emaWidth = mw
                    emaHeight = mh
                    emaFloatBuffer = try makeFloatPixelBuffer(width: mw, height: mh)
                    if opts.decontaminate {
                        deconFloatBuffer = try makeFloatPixelBuffer(width: mw, height: mh)
                    }
                } else if opts.decontaminate && deconFloatBuffer == nil {
                    deconFloatBuffer = try makeFloatPixelBuffer(width: mw, height: mh)
                }

                guard let floatBuf = emaFloatBuffer else {
                    throw CutoutError.processingFailed("EMA float buffer missing")
                }

                var frameFgSum: Double = 0.0
                do {
                    CVPixelBufferLockBaseAddress(maskBuffer, .readOnly)
                    defer { CVPixelBufferUnlockBaseAddress(maskBuffer, .readOnly) }
                    CVPixelBufferLockBaseAddress(floatBuf, [])
                    defer { CVPixelBufferUnlockBaseAddress(floatBuf, []) }

                    guard let rawBase = CVPixelBufferGetBaseAddress(maskBuffer),
                          let floatBase = CVPixelBufferGetBaseAddress(floatBuf) else {
                        throw CutoutError.processingFailed("Pixel buffer base address is nil")
                    }

                    let rawBPR = CVPixelBufferGetBytesPerRow(maskBuffer)
                    let outBPR = CVPixelBufferGetBytesPerRow(floatBuf)
                    let rawPtr = rawBase.assumingMemoryBound(to: UInt8.self)
                    let inv255: Float = 1.0 / 255.0

                    if needReset || emaAlpha >= 0.9999 {
                        for y in 0..<mh {
                            let rowIn = rawPtr.advanced(by: y * rawBPR)
                            let rowState = floatBase.advanced(by: y * outBPR).assumingMemoryBound(to: Float.self)
                            for x in 0..<mw {
                                let v = Float(rowIn[x]) * inv255
                                rowState[x] = v
                                frameFgSum += Double(v)
                            }
                        }
                        emaInitialized = true
                    } else {
                        // Pass 1: Strided frame-level mean L1 diff for fast hard-cut detection.
                        let strideStep = (mw >= 128 && mh >= 128) ? 4 : 1
                        var l1Sum: Float = 0.0
                        var l1Count = 0
                        var y = 0
                        while y < mh {
                            let rowIn = rawPtr.advanced(by: y * rawBPR)
                            let rowState = floatBase.advanced(by: y * outBPR).assumingMemoryBound(to: Float.self)
                            var x = 0
                            while x < mw {
                                let raw = Float(rowIn[x]) * inv255
                                l1Sum += abs(raw - rowState[x])
                                l1Count += 1
                                x += strideStep
                            }
                            y += strideStep
                        }
                        let meanL1 = l1Sum / Float(max(1, l1Count))

                        if meanL1 >= cutThreshold {
                            // Hard cut / drastic scene change: reset EMA immediately so ghosts don't linger.
                            cutResets += 1
                            for rowY in 0..<mh {
                                let rowIn = rawPtr.advanced(by: rowY * rawBPR)
                                let rowState = floatBase.advanced(by: rowY * outBPR).assumingMemoryBound(to: Float.self)
                                for x in 0..<mw {
                                    let v = Float(rowIn[x]) * inv255
                                    rowState[x] = v
                                    frameFgSum += Double(v)
                                }
                            }
                        } else {
                            // Pass 2: In-place motion-adaptive temporal EMA.
                            // Small pixel diffs (edge flicker) get full smoothing (emaAlpha);
                            // large local pixel diffs (fast hands/arms) smoothly ramp alpha toward 1.0
                            // to prevent trailing motion ghosts.
                            for rowY in 0..<mh {
                                let rowIn = rawPtr.advanced(by: rowY * rawBPR)
                                let rowState = floatBase.advanced(by: rowY * outBPR).assumingMemoryBound(to: Float.self)
                                for x in 0..<mw {
                                    let raw = Float(rowIn[x]) * inv255
                                    let prev = rowState[x]
                                    let diff = abs(raw - prev)
                                    let effAlpha: Float
                                    if diff <= 0.25 {
                                        effAlpha = emaAlpha
                                    } else if diff >= 0.65 {
                                        effAlpha = 1.0
                                    } else {
                                        let u = (diff - 0.25) * 2.5
                                        let smooth = u * u * (3.0 - 2.0 * u)
                                        effAlpha = emaAlpha + (1.0 - emaAlpha) * smooth
                                    }
                                    let blended = effAlpha * raw + (1.0 - effAlpha) * prev
                                    rowState[x] = blended
                                    frameFgSum += Double(blended)
                                }
                            }
                        }
                    }
                }

                totalForegroundSum += frameFgSum / Double(max(1, count))

                let ciInputBuf: CVPixelBuffer
                if opts.decontaminate, let deconBuf = deconFloatBuffer {
                    decontaminateHairBorder(
                        emaBuffer: floatBuf,
                        sourceBuffer: inputPixelBuffer,
                        outBuffer: deconBuf,
                        scratch: &deconScratch
                    )
                    ciInputBuf = deconBuf
                } else {
                    ciInputBuf = floatBuf
                }

                let rawCI = CIImage(cvPixelBuffer: ciInputBuf)
                finalCI = applyContrastAndFeather(
                    matteImage: rawCI,
                    sourceWidth: mw,
                    sourceHeight: mh,
                    targetWidth: targetWidth,
                    targetHeight: targetHeight,
                    feather: opts.feather,
                    decontaminate: opts.decontaminate
                )
            } else {
                // No person detected in frame -> clean black background matte.
                emaInitialized = false
                finalCI = blackImage
            }

            // Acquire pooled BGRA buffer and render on Metal GPU.
            var outPixelBufferOpt: CVPixelBuffer?
            let poolStatus = CVPixelBufferPoolCreatePixelBuffer(
                kCFAllocatorDefault,
                pixelBufferPool,
                &outPixelBufferOpt
            )
            guard poolStatus == kCVReturnSuccess, let outPixelBuffer = outPixelBufferOpt else {
                throw CutoutError.processingFailed("Failed to get output CVPixelBuffer (\(poolStatus))")
            }

            ciContext.render(finalCI, to: outPixelBuffer, bounds: targetRect, colorSpace: nil)

            while !writerInput.isReadyForMoreMediaData {
                if writer.status == .failed || writer.status == .cancelled {
                    let msg = writer.error?.localizedDescription ?? "writer failed while waiting"
                    throw CutoutError.processingFailed(msg)
                }
                Thread.sleep(forTimeInterval: 0.001)
            }

            let pts = CMTimeMultiply(frameDurationCM, multiplier: Int32(frameIndex))
            guard adaptor.append(outPixelBuffer, withPresentationTime: pts) else {
                let msg = writer.error?.localizedDescription ?? "adaptor.append returned false"
                throw CutoutError.processingFailed("Failed appending matte frame \(frameIndex): \(msg)")
            }

            frameIndex += 1
        }
    }

    if reader.status == .failed {
        let msg = reader.error?.localizedDescription ?? "reader failed"
        throw CutoutError.processingFailed("AVAssetReader error: \(msg)")
    }
    guard frameIndex > 0 else {
        throw CutoutError.processingFailed("No video frames decoded from range [\(startSec), \(endSec)]")
    }

    let endSessionTime = CMTimeMultiply(frameDurationCM, multiplier: Int32(frameIndex))
    writerInput.markAsFinished()
    writer.endSession(atSourceTime: endSessionTime)
    await writer.finishWriting()

    guard writer.status == .completed else {
        let msg = writer.error?.localizedDescription ?? "writer status \(writer.status.rawValue)"
        throw CutoutError.processingFailed("AVAssetWriter finish failed: \(msg)")
    }

    let elapsed = Date().timeIntervalSince(wallStart)
    let actualDuration = CMTimeGetSeconds(endSessionTime)
    let avgFg = totalForegroundSum / Double(max(1, frameIndex))

    var summary: [String: Any] = [
        "ok": true,
        "output": resolvedOutputURL.path,
        "width": targetWidth,
        "height": targetHeight,
        "fps": opts.fps,
        "frames": frameIndex,
        "duration_sec": (actualDuration * 10000.0).rounded() / 10000.0,
        "codec": useHEVC ? "hevc" : "h264",
        "quality": opts.quality,
        "decontaminate": opts.decontaminate,
        "vision_mask_size": [lastMaskWidth, lastMaskHeight],
        "cut_resets": cutResets,
        "avg_foreground": (avgFg * 10000.0).rounded() / 10000.0,
        "elapsed_sec": (elapsed * 1000.0).rounded() / 1000.0,
    ]
    if let headOut = opts.headBoxOutPath, !headOut.isEmpty {
        let headPayload = buildHeadBoxPayload(samples: faceSamples, sampleCount: faceSampleCount)
        try writeHeadBoxJSON(headPayload, to: headOut)
        summary["head_box"] = headPayload
    }
    if let jsonData = try? JSONSerialization.data(withJSONObject: summary, options: [.sortedKeys]),
       let jsonStr = String(data: jsonData, encoding: .utf8) {
        print(jsonStr)
    }
}

// Top-level async entry point (compiles cleanly via `swiftc -O vision_cutout.swift -o ...`).
do {
    let options = try parseArgs(CommandLine.arguments)
    try await runCutout(options)
} catch {
    let msg = "\(error)\n"
    FileHandle.standardError.write(Data(msg.utf8))
    exit(1)
}
