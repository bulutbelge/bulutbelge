cask "bulutbelge" do
  arch arm: "aarch64", intel: "x64"

  version "0.1.4"
  sha256 arm:   "f6acd7bfc2d314b783fb15385d6ef3886f83387e0bd59225899a46cf469129a8",
         intel: "e589510bb901d2682670f82c0c4ea9d2b4b26ffbd8ac632ecb0cea58abebc7c9"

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
