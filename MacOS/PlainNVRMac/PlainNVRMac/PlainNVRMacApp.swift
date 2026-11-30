import SwiftUI

@main
struct PlainNVRMacApp: App {
    @StateObject private var viewModel = PlainNVRViewModel()

    var body: some Scene {
        WindowGroup("Harpia NVR") {
            MacContentView()
                .environmentObject(viewModel)
                .frame(minWidth: 980, minHeight: 640)
        }
        .windowResizability(.contentSize)
    }
}
