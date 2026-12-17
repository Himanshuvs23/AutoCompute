// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "AutoComputeHelper",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "AutoComputeHelper", targets: ["AutoComputeHelper"])
    ],
    targets: [
        .executableTarget(
            name: "AutoComputeHelper",
            path: "Sources/AutoComputeHelper"
        )
    ]
)
