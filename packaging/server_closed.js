/* 서버가 꺼졌을 때 Streamlit이 띄우는 영어 창을 한국어로 (2026-11-10).
   scripts/build_package.py가 패키지의 lib/streamlit/static/index.html <head>에 넣음.
   Streamlit은 이 창의 문구를 바꾸는 설정이 없어, 창이 뜨면 그 창 안의 글자만 바꿉니다.
   - 127.0.0.1로 열면 «Streamlit server is not responding. Are you connected to the internet?»(인터넷 문제로 오해),
     localhost로 열면 «Is Streamlit still running? … streamlit run yourscript.py»가 나왔음.
   - 아래 영어 문장이 Streamlit 화면 파일에 그대로 있는지 tests/unit/test_packaging.py가 확인함
     (Streamlit을 올려 문구가 바뀌면 시험이 깨져서 알 수 있음). */
(function () {
  var TITLE = { "Connection error": "오름 서버가 꺼졌습니다" };
  var BODY = [
    "Is Streamlit still running?",
    "Streamlit server is not responding.",
  ];
  var KO =
    "서버 창(«오름 서버 - 닫지 마세요»)이 닫혔거나 멈췄습니다. " +
    "오름 폴더의 start.bat을 다시 실행해 주세요. 앞에서 만든 보고서 파일은 오름 폴더 안 runs 폴더에 남아 있습니다.";
  var HIDE = "streamlit run yourscript.py";

  function fix(dialog) {
    var walk = document.createTreeWalker(dialog, NodeFilter.SHOW_TEXT);
    var node;
    while ((node = walk.nextNode())) {
      var t = node.nodeValue.trim();
      if (TITLE[t]) {
        node.nodeValue = TITLE[t];
      } else if (BODY.some(function (b) { return t.indexOf(b) === 0; })) {
        node.nodeValue = KO;
      } else if (t === HIDE) {
        var box = node.parentElement && node.parentElement.closest("pre, [data-testid='stCode']");
        (box || node.parentElement).style.display = "none";
      }
    }
  }

  function scan() {
    var dialogs = document.querySelectorAll("[role='dialog']");
    for (var i = 0; i < dialogs.length; i++) {
      var text = dialogs[i].textContent || "";
      if (text.indexOf("Connection error") !== -1 || BODY.some(function (b) { return text.indexOf(b) !== -1; })) {
        fix(dialogs[i]);
      }
    }
  }

  function start() {
    new MutationObserver(scan).observe(document.body, { childList: true, subtree: true, characterData: true });
  }
  if (document.body) start();
  else document.addEventListener("DOMContentLoaded", start);
})();
