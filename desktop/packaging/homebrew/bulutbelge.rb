cask "bulutbelge" do
  arch arm: "aarch64", intel: "x64"

  version "0.2.0"
  sha256 arm:   "074a014d4f04b626cf5d24ac6e5c8f185df2abaad4ed17aa0c525e20e54fda95",
         intel: "efe650a9f528fe5bc96f00d7e5d9ed1ba0d6410cf24aead0a1027f1cdd7e2adc"

  url "https://github.com/bulutbelge/bulutbelge/releases/download/v#{version}/BulutBelge_#{version}_#{arch}.dmg"
  name "BulutBelge"
  desc "Offline personal data detection and redaction for documents"
  homepage "https://bulutbelge.com/"

  livecheck do
    url :url
    strategy :github_latest
  end

  on_intel do
    depends_on macos: :ventura
  end

  app "BulutBelge.app"
  binary "#{appdir}/BulutBelge.app/Contents/Resources/engine/bulutbelge-engine", target: "bulutbelge"

  zap trash: [
    "~/Library/Application Support/com.proteksistem.bulutbelge",
    "~/Library/Caches/com.proteksistem.bulutbelge",
    "~/Library/WebKit/com.proteksistem.bulutbelge",
  ]
end
