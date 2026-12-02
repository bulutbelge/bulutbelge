cask "bulutbelge" do
  arch arm: "aarch64", intel: "x64"

  version "0.1.5"
  sha256 arm:   "b3c274d8f9a6b83a73c973b790b77ea842597c7d64ddf1e2ae03c5f74cee09fc",
         intel: "6c17cfba034d4ac99969048a5f7dbc295a6c3dd5c34cf03c545b75c66c2b6475"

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
