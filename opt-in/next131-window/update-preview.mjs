import {mountUpdateWindow} from './update-window.mjs';
// Visual fixture only. No download, updater IPC, network request, or countdown.
mountUpdateWindow(document.querySelector('dialog'),{
  begin: async report => report({phase:'failed'}),
}).show();
document.querySelector('#updateStatus').textContent = '미리보기입니다. 설치는 실행되지 않아요.';
