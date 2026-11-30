import SwiftUI

@main
struct HarpiaNVRMacApp: App {
    @StateObject private var viewModel = HarpiaNVRViewModel()

    var body: some Scene {
        WindowGroup("Harpia NVR") {
            MacContentView()
                .environmentObject(viewModel)
                .frame(minWidth: 980, minHeight: 640)
        }
        .windowResizability(.contentSize)
    }
}
