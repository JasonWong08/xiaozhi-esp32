"""Ensure deferred TTS captions cannot repaint a closed conversation."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


def scheduled_body(block):
    start = block.index("{", block.index("Schedule("))
    depth, end = 1, start + 1
    while depth:
        depth += (block[end] == "{") - (block[end] == "}")
        end += 1
    return block[start + 1:end - 1]


class TtsClosedChannelTests(unittest.TestCase):
    def test_deferred_caption_rechecks_channel_at_execution(self):
        compiler = shutil.which("g++") or shutil.which("clang++")
        if not compiler:
            self.skipTest("requires a host C++17 compiler")
        source = (ROOT / "main/application.cc").read_text(encoding="utf-8")
        tts = source.split('else if (strcmp(type->valuestring, "tts") == 0)', 1)[1]
        tts = tts.split('else if (strcmp(type->valuestring, "stt") == 0)', 1)[0]
        sentence = scheduled_body(tts.split('if (strcmp(state->valuestring, "sentence_start") == 0)', 1)[1])
        driver = r'''
#include <cassert>
#include <cstdint>
#include <functional>
#include <string>
#include <utility>
#include <vector>
#define ESP_LOGW(...) ((void)0)
struct FakeProtocol { bool open=false; bool IsAudioChannelOpened() const { return open; } };
struct Display {
    int updates=0;
    void AddTextGlyphs(const std::vector<int>&, uint8_t) { ++updates; }
    void SetChatMessage(const char*, const char*) { ++updates; }
};
struct Application {
    FakeProtocol* protocol_=nullptr;
    Display ui;
    std::vector<std::function<void()>> pending;
    void Schedule(std::function<void()> task) { pending.push_back(std::move(task)); }
    void Run() { auto tasks=std::move(pending); pending.clear(); for(auto& task:tasks) task(); }
    void Sentence() {
        auto* display=&ui;
        Schedule([this,display,message=std::string("test"),glyphs=std::vector<int>{1},bpp=uint8_t(1)]() {
            @SENTENCE@
        });
    }
};
int main() {
    FakeProtocol protocol;
    Application app; app.protocol_=&protocol;
    app.Sentence(); app.Run(); assert(app.ui.updates==0);
    protocol.open=true; app.Sentence(); app.Run(); assert(app.ui.updates==2);
    app.Sentence(); protocol.open=false; app.Run(); assert(app.ui.updates==2);
    protocol.open=true; app.Sentence(); app.protocol_=nullptr; app.Run();
    assert(app.ui.updates==2);
}
'''.replace("@SENTENCE@", sentence)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            cpp, exe = path / "tts.cc", path / "tts.exe"
            cpp.write_text(driver, encoding="utf-8")
            compiled = subprocess.run([compiler, "-std=c++17", str(cpp), "-o", str(exe)], capture_output=True)
            self.assertEqual(compiled.returncode, 0, (compiled.stdout + compiled.stderr).decode(errors="replace"))
            result = subprocess.run([str(exe)], capture_output=True)
            self.assertEqual(result.returncode, 0, (result.stdout + result.stderr).decode(errors="replace"))
