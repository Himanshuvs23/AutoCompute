// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "AutoComputeHelper",
    platforms: [.macOS(.v15)],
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
