# Harpia NVR for macOS

This directory contains the native macOS SwiftUI client. Open
`HarpiaNVRMac/HarpiaNVRMac.xcodeproj` in Xcode and run the `HarpiaNVRMac` scheme.

The target shares the API client, data models, and native WebRTC session with
the iPhone app. Its macOS views provide Live, Cameras, Recordings, and Settings.
Live playback prefers WebRTC and uses AVPlayer for HLS compatibility. The Mac
target uses the same bundle identifier as the iPhone target so both platforms
belong to the same App Store Connect app record. It is sandboxed with outbound
network access; the user supplies their own Harpia NVR server address.

Build locally with:

```sh
xcodebuild -project MacOS/HarpiaNVRMac/HarpiaNVRMac.xcodeproj \
  -scheme HarpiaNVRMac -destination 'platform=macOS' build
```
