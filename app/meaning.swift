// Turns text into numbers with the language model that is part of macOS. Nothing is downloaded or sent anywhere.
// "count": how often each word occurs, as JSON. "embed": one normalised vector per text, as 32-bit floats.
// A rare word says more about what a text is about than a common one, so it counts for more
// (Arora et al. 2017, "A Simple but Tough-to-Beat Baseline for Sentence Embeddings").
import Foundation
import NaturalLanguage

struct Input: Decodable { let texts: [String]; let words: [String: Double]? }

guard let model = NLContextualEmbedding(language: .simplifiedChinese), model.hasAvailableAssets, (try? model.load()) != nil,
      let input = try? JSONDecoder().decode(Input.self, from: FileHandle.standardInput.readDataToEndOfFile()) else { exit(3) }

func tokens(_ text: String, _ visit: (String, [Double]) -> Void) {
    guard let result = try? model.embeddingResult(for: text, language: .simplifiedChinese) else { return }
    result.enumerateTokenVectors(in: text.startIndex..<text.endIndex) { vector, range in
        visit(text[range].lowercased(), vector)
        return true
    }
}

if CommandLine.arguments.last == "count" {
    var found: [String: Double] = [:]
    for text in input.texts { tokens(text) { word, _ in found[word, default: 0] += 1 } }
    FileHandle.standardOutput.write(try JSONEncoder().encode(found))
} else {
    let words = input.words ?? [:], total = max(1, words.values.reduce(0, +)), rare = 2e-4
    var out = Data()
    for text in input.texts {
        var sum = [Double](repeating: 0, count: model.dimension)
        tokens(text) { word, vector in
            let size = vector.reduce(0) { $0 + $1 * $1 }.squareRoot()
            if size == 0 { return }
            let weight = rare / (rare + (words[word] ?? 0) / total) / size
            for i in 0..<min(sum.count, vector.count) { sum[i] += weight * vector[i] }
        }
        let size = max(sum.reduce(0) { $0 + $1 * $1 }.squareRoot(), 1e-12)
        sum.map { Float32($0 / size) }.withUnsafeBufferPointer { out.append(Data(buffer: $0)) }
    }
    FileHandle.standardOutput.write(out)
}
