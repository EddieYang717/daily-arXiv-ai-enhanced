let preferences;

function renderSettings() {
  for (const kind of ['authors', 'keywords']) {
    const list = document.getElementById(kind === 'authors' ? 'selectedAuthors' : 'selectedKeywords');
    list.replaceChildren();
    if (!preferences[kind].length) {
      const empty = document.createElement('div');
      empty.className = 'empty-tag-message';
      empty.textContent = 'No ' + kind + ' added yet.';
      list.append(empty);
    }
    for (const item of preferences[kind]) {
      const tag = document.createElement('span');
      tag.className = 'category-button';
      tag.textContent = item;
      const remove = document.createElement('button');
      remove.className = 'remove-tag';
      remove.setAttribute('aria-label', 'Remove ' + item);
      remove.textContent = '×';
      remove.onclick = () => saveSettings({
        ...preferences, [kind]: preferences[kind].filter(value => value !== item)
      });
      tag.append(remove);
      list.append(tag);
    }
  }
}

async function loadSettings() {
  try {
    preferences = await Preferences.load();
    renderSettings();
  } catch {
    showNotification('Could not load preferences. Import a backup or reset to defaults.', 'info');
  }
}

function saveSettings(next) {
  try {
    preferences = Preferences.save(next);
  } catch {
    showNotification('Could not save. Check browser storage.', 'info');
    return false;
  }
  renderSettings();
  showNotification('Saved in this browser.');
  return true;
}

async function importSettings(file) {
  let next;
  try {
    next = Preferences.parse(JSON.parse(await file.text()));
  } catch {
    showNotification('Invalid JSON. Both authors and keywords must be lists of strings.', 'info');
    return;
  }
  if (confirm(`Replace both lists with ${next.authors.length} authors and ${next.keywords.length} keywords?`)) {
    saveSettings(next);
  }
}

function exportSettings() {
  if (!preferences) return;
  const blob = new Blob([JSON.stringify(preferences, null, 2)], { type: 'application/json' });
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = 'arxiv-preferences.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

document.addEventListener('DOMContentLoaded', async () => {
  fetchGitHubStats();
  await loadSettings();
  for (const kind of ['authors', 'keywords']) {
    const author = kind === 'authors';
    const input = document.getElementById(author ? 'authorInput' : 'keywordInput');
    const add = () => {
      if (!preferences) return;
      const next = Preferences.normalize([...preferences[kind], ...input.value.split(/[,，]/)]);
      if (next.length === preferences[kind].length) {
        showNotification('Enter a new name or keyword.', 'info');
        return;
      }
      if (saveSettings({ ...preferences, [kind]: next })) input.value = '';
    };
    document.getElementById(author ? 'addAuthor' : 'addKeyword').onclick = add;
    input.onkeydown = event => {
      if (event.key === 'Enter' && !event.isComposing) add();
    };
    document.getElementById(author ? 'copyAuthors' : 'copyKeywords').onclick = () => {
      if (!preferences?.[kind].length) return showNotification('Nothing to copy.', 'info');
      copyToClipboard(preferences[kind].join(', '), 'Copied to clipboard!');
    };
  }

  const picker = document.getElementById('preferencesFile');
  document.getElementById('importSettings').onclick = () => picker.click();
  picker.onchange = () => {
    if (picker.files.length) importSettings(picker.files[0]);
    picker.value = '';
  };
  document.getElementById('exportSettings').onclick = exportSettings;
  document.getElementById('resetSettings').onclick = async () => {
    if (!confirm('Replace both lists with the site defaults?')) return;
    try {
      saveSettings(await Preferences.defaults());
    } catch {
      showNotification('Could not load defaults. Lists unchanged.', 'info');
    }
  };
  window.addEventListener('storage', event => {
    if (event.key === Preferences.key || event.key === null) loadSettings();
  });
  window.addEventListener('pageshow', event => {
    if (event.persisted) loadSettings();
  });
});

// 复制到剪切板的通用函数
function copyToClipboard(text, successMessage) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(() => {
      showNotification(successMessage, 'success');
    }).catch(err => {
      console.error('复制失败:', err);
      fallbackCopyText(text, successMessage);
    });
  } else {
    fallbackCopyText(text, successMessage);
  }
}

// 后备复制方法（用于不支持 clipboard API 的浏览器）
function fallbackCopyText(text, successMessage) {
  const textArea = document.createElement('textarea');
  textArea.value = text;
  textArea.style.position = 'fixed';
  textArea.style.left = '-9999px';
  document.body.appendChild(textArea);
  textArea.select();

  try {
    document.execCommand('copy');
    showNotification(successMessage, 'success');
  } catch (err) {
    console.error('复制失败:', err);
    showNotification('Failed to copy to clipboard', 'info');
  }

  document.body.removeChild(textArea);
}

// 显示通知
function showNotification(message, type = 'success') {
  document.querySelector('.settings-notification')?.remove();
  const notification = document.createElement('div');
  notification.className = 'settings-notification';
  notification.setAttribute('role', 'status');
  document.body.appendChild(notification);

  // 根据类型设置图标
  let icon = '';
  let bgColor = 'var(--primary-color)';
  
  if (type === 'success') {
    icon = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M9 16.17L4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41L9 16.17z" fill="currentColor"/></svg>';
  } else if (type === 'info') {
    icon = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 15c-.55 0-1-.45-1-1v-4c0-.55.45-1 1-1s1 .45 1 1v4c0 .55-.45 1-1 1zm1-8h-2V7h2v2z" fill="currentColor"/></svg>';
    bgColor = '#3b82f6';
  }
  
  // 设置通知内容和样式
  notification.innerHTML = icon;
  notification.append(message);
  notification.style.pointerEvents = 'none';
  notification.style.display = 'flex';
  notification.style.alignItems = 'center';
  notification.style.gap = '8px';
  notification.style.position = 'fixed';
  notification.style.bottom = '20px';
  notification.style.right = '20px';
  notification.style.backgroundColor = bgColor;
  notification.style.color = 'white';
  notification.style.padding = '12px 20px';
  notification.style.borderRadius = 'var(--radius-sm)';
  notification.style.boxShadow = 'var(--shadow-md)';
  notification.style.zIndex = '1000';
  notification.style.opacity = '0';
  notification.style.transform = 'translateY(20px)';
  notification.style.transition = 'opacity 0.3s ease, transform 0.3s ease';
  
  // 显示通知
  setTimeout(() => {
    notification.style.opacity = '1';
    notification.style.transform = 'translateY(0)';
  }, 10);
  
  // 3秒后隐藏通知
  setTimeout(() => {
    notification.style.opacity = '0';
    notification.style.transform = 'translateY(20px)';
    
    // 动画结束后移除元素
    setTimeout(() => {
      if (notification.parentNode) {
        notification.parentNode.removeChild(notification);
      }
    }, 300);
  }, 3000);
}

// 获取GitHub统计数据
async function fetchGitHubStats() {
  try {
    const response = await fetch('https://api.github.com/repos/dw-dengwei/daily-arXiv-ai-enhanced');
    const data = await response.json();
    const starCount = data.stargazers_count;
    const forkCount = data.forks_count;
    
    document.getElementById('starCount').textContent = starCount;
    document.getElementById('forkCount').textContent = forkCount;
  } catch (error) {
    console.error('获取GitHub统计数据失败:', error);
    document.getElementById('starCount').textContent = '?';
    document.getElementById('forkCount').textContent = '?';
  }
} 
