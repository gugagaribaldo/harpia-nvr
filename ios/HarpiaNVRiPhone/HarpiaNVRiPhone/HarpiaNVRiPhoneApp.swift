import SwiftUI

@main
struct HarpiaNVRiPhoneApp: App {
    @StateObject private var viewModel = HarpiaNVRViewModel()

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environmentObject(viewModel)
        }
    }
}
