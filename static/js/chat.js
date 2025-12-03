(function(){
  if (typeof window.$ === 'undefined') {
    document.addEventListener('DOMContentLoaded', function(){
      alert('jQuery未加载，请将 jquery-3.7.1.min.js 拷贝到 /static/js/ 目录后刷新页面');
    });
    return;
  }

  let ws = null;
  let me = null; // 可在后期从后端注入我的昵称
  const botStreams = {}; // 记录AI流式文本
  let reconnectTimer = null;
  let reconnectDelay = 1000; // 初始重连间隔 1s，逐步递增到 10s

  function connect(){
    const protocol = location.protocol === 'https:' ? 'wss' : 'ws';
    // 若已连接，避免重复建立
    if (ws && ws.readyState === WebSocket.OPEN) {
      return;
    }
    // 清除之前的重连定时器
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    try {
      ws = new WebSocket(protocol + '://' + location.host + '/ws');
    } catch (e) {
      console.warn('WebSocket 创建失败：', e);
    }
    if (!ws) return;
    ws.onopen = function(){
      console.log('WebSocket connected');
      // 连接成功后重置重连间隔
      reconnectDelay = 1000;
    };
    ws.onmessage = function(evt){
      try{
        const msg = JSON.parse(evt.data);
        renderMessage(msg);
      }catch(e){
        const msg = typeof evt.data === 'string' ? evt.data : '';
        renderMessage({type:'chat', nickname:'未知', content: msg, timestamp: new Date().toLocaleString()});
      }
    };
    ws.onerror = function(err){
      console.warn('WebSocket error:', err);
    };
    ws.onclose = function(){
      console.log('WebSocket closed');
      // 断线自动重连（指数退避到 10s）
      reconnectTimer = setTimeout(function(){
        reconnectDelay = Math.min(reconnectDelay * 2, 10000);
        connect();
      }, reconnectDelay);
    };
  }

  function ensureBotItem(id, nickname, timestamp){
    const $list = $('#messages');
    let $item = $list.find('#bot-'+id);
    if($item.length){ return $item; }
    const html = [
      '<li class="message other" id="bot-'+id+'">',
        '<img class="avatar" src="/static/img/avatar-other.svg" alt="头像" />',
        '<div class="bubble">',
          '<div class="nick">' + escapeHtml(nickname || '成小理') + '</div>',
          '<div class="text"></div>',
          '<div class="time">' + (timestamp || '') + '</div>',
        '</div>',
      '</li>'
    ].join('');
    $list.append(html);
    // 统一滚动到底部
    scrollMessagesToBottom();
    return $list.find('#bot-'+id);
  }

  function appendBotDelta(id, delta){
    if(!delta) return;
    botStreams[id] = (botStreams[id] || '') + delta;
    const $item = ensureBotItem(id, '成小理', '');
    const $text = $item.find('.text');
    // 将累积文本安全渲染（支持换行）
    $text.html(formatText(botStreams[id]));
    // 统一滚动到底部
    scrollMessagesToBottom();
  }

  function finalizeBotStream(id, timestamp){
    const $item = ensureBotItem(id, '成小理', timestamp || '');
    const $bubble = $item.find('.bubble');
    // 若需要可在此添加“已完成”标识
    // 统一滚动到底部
    scrollMessagesToBottom();
  }

  function renderMessage(m){
    const $list = $('#messages');
    if(m.type === 'system'){
      $list.append('<li class="system">' + escapeHtml(m.content) + '</li>');
    } else if(m.type === 'bot'){
      const item = [
        '<li class="message other">',
          '<img class="avatar" src="/static/img/avatar-other.svg" alt="头像" />',
          '<div class="bubble">',
            '<div class="nick">' + (m.nickname || '系统助手') + '</div>',
            '<div class="text">' + formatText(m.content) + '</div>',
            '<div class="time">' + (m.timestamp || '') + '</div>',
          '</div>',
        '</li>'
      ].join('');
      $list.append(item);
    } else if(m.type === 'users'){
      renderUsers(m.list || []);
    } else if(m.type === 'movie'){
      const who = (m.nickname || '') === me ? 'me' : 'other';
      const avatar = who === 'me' ? '/static/img/avatar-me.svg' : '/static/img/avatar-other.svg';
      const src = typeof m.src === 'string' ? m.src : '';
      const urlText = m.url ? ('原始地址：' + escapeHtml(m.url)) : '';
      const item = who === 'me' ? [
        '<li class="message me">',
          '<div class="bubble">',
            '<div class="nick">' + escapeHtml(m.nickname || '匿名') + '</div>',
            '<div class="text">' + urlText + '</div>',
            '<iframe class="movie-frame" src="' + escapeHtml(src) + '" width="400" height="400" frameborder="0" allowfullscreen></iframe>',
            '<div class="time">' + (m.timestamp || '') + '</div>',
          '</div>',
          '<img class="avatar" src="' + avatar + '" alt="头像" />',
        '</li>'
      ].join('') : [
        '<li class="message other">',
          '<img class="avatar" src="' + avatar + '" alt="头像" />',
          '<div class="bubble">',
            '<div class="nick">' + escapeHtml(m.nickname || '匿名') + '</div>',
            '<div class="text">' + urlText + '</div>',
            '<iframe class="movie-frame" src="' + escapeHtml(src) + '" width="400" height="400" frameborder="0" allowfullscreen></iframe>',
            '<div class="time">' + (m.timestamp || '') + '</div>',
          '</div>',
        '</li>'
      ].join('');
      $list.append(item);
      // 如果存在 iframe，监听其加载完成后再次滚动
      var $last = $list.children('li:last');
      $last.find('iframe.movie-frame').on('load', function(){ setTimeout(scrollMessagesToBottom, 50); });
    } else if(m.type === 'weather'){
      const who = (m.nickname || '') === me ? 'me' : 'other';
      const avatar = who === 'me' ? '/static/img/avatar-me.svg' : '/static/img/avatar-other.svg';
      const hasCard = (m.city || m.date || m.day || (Array.isArray(m.realtime) && m.realtime.length));
      let cardHtml = '';
      if (hasCard){
        const city = m.city || '';
        const date = m.date || '';
        const day = m.day || '';
        const high = (m.high !== undefined && m.high !== null) ? (m.high + '℃') : '';
        const low = (m.low !== undefined && m.low !== null) ? (m.low + '℃') : '';
        const desc = m.desc || '';
        const wind = m.wind || '';
        const rt = Array.isArray(m.realtime) ? m.realtime : [];
        const rtList = rt.slice(0,8).map(function(it){
          const t = [
            it.time ? ('<span class="rt-time">' + escapeHtml(it.time) + '</span>') : '',
            it.temp ? ('<span class="rt-temp">' + escapeHtml(it.temp) + '℃</span>') : '',
            it.weather ? ('<span class="rt-weather">' + escapeHtml(it.weather) + '</span>') : '',
            it.humidity ? ('<span class="rt-humidity">' + escapeHtml(it.humidity) + '</span>') : '',
            it.wind_dir || it.wind_speed ? ('<span class="rt-wind">' + escapeHtml((it.wind_dir||'') + ' ' + (it.wind_speed||'')) + '</span>') : ''
          ].filter(Boolean).join(' · ');
          return '<li class="rt-item">' + t + '</li>';
        }).join('');
        cardHtml = [
          '<div class="weather-card">',
            '<div class="weather-header">',
              city ? ('<div class="weather-city">' + escapeHtml(city) + '</div>') : '',
              '<div class="weather-sub">',
                (date ? ('<span class="weather-date">' + escapeHtml(date) + '</span>') : ''),
                (day ? ('<span class="weather-day">' + escapeHtml(day) + '</span>') : ''),
              '</div>',
            '</div>',
            '<div class="weather-main">',
              (desc ? ('<div class="weather-desc">' + escapeHtml(desc) + '</div>') : ''),
              ((high || low) ? ('<div class="weather-temp">' + escapeHtml(low) + (high?(' ~ ' + escapeHtml(high)):'') + '</div>') : ''),
              (wind ? ('<div class="weather-wind">' + escapeHtml(wind) + '</div>') : ''),
            '</div>',
            (rtList ? ('<ul class="weather-rt">' + rtList + '</ul>') : ''),
          '</div>'
        ].join('');
      }
      const item = who === 'me' ? [
        '<li class="message me">',
          '<div class="bubble">',
            '<div class="nick">' + escapeHtml(m.nickname || '匿名') + '</div>',
            '<div class="text">' + (cardHtml || '天气查询') + '</div>',
            '<div class="time">' + (m.timestamp || '') + '</div>',
          '</div>',
          '<img class="avatar" src="' + avatar + '" alt="头像" />',
        '</li>'
      ].join('') : [
        '<li class="message other">',
          '<img class="avatar" src="' + avatar + '" alt="头像" />',
          '<div class="bubble">',
            '<div class="nick">' + escapeHtml(m.nickname || '匿名') + '</div>',
            '<div class="text">' + (cardHtml || '天气查询') + '</div>',
            '<div class="time">' + (m.timestamp || '') + '</div>',
          '</div>',
        '</li>'
      ].join('');
      $list.append(item);
      var $lastW = $list.children('li:last');
      $lastW.find('iframe.movie-frame').on('load', function(){ setTimeout(scrollMessagesToBottom, 50); });
    } else if(m.type === 'music'){
      const who = (m.nickname || '') === me ? 'me' : 'other';
      const avatar = who === 'me' ? '/static/img/avatar-me.svg' : '/static/img/avatar-other.svg';
      const title = m.name || m.title || '未知歌曲';
      const singer = m.singer || m.artist || '';
      const cover = m.cover || m.image || m.picurl || '';
      const audioSrc = m.url || m.musicUrl || m.mp3 || m.src || '';
      const infoHtml = [
        '<div class="music-card">',
          cover ? ('<div class="music-cover"><img src="' + escapeHtml(cover) + '" alt="封面"/></div>') : '',
          '<div class="music-info">',
            '<div class="music-title">' + escapeHtml(title) + '</div>',
            (singer ? ('<div class="music-singer">' + escapeHtml(singer) + '</div>') : ''),
            (audioSrc ? ('<audio class="music-audio" src="' + escapeHtml(audioSrc) + '" controls preload="none"></audio>') : '<div class="music-error">无可播放音源</div>'),
          '</div>',
        '</div>'
      ].join('');
      const item = who === 'me' ? [
        '<li class="message me">',
          '<div class="bubble">',
            '<div class="nick">' + escapeHtml(m.nickname || '匿名') + '</div>',
            '<div class="text">' + infoHtml + '</div>',
            '<div class="time">' + (m.timestamp || '') + '</div>',
          '</div>',
          '<img class="avatar" src="' + avatar + '" alt="头像" />',
        '</li>'
      ].join('') : [
        '<li class="message other">',
          '<img class="avatar" src="' + avatar + '" alt="头像" />',
          '<div class="bubble">',
            '<div class="nick">' + escapeHtml(m.nickname || '匿名') + '</div>',
            '<div class="text">' + infoHtml + '</div>',
            '<div class="time">' + (m.timestamp || '') + '</div>',
          '</div>',
        '</li>'
      ].join('');
      $list.append(item);
    } else if(m.type === 'news'){
      const who = (m.nickname || '') === me ? 'me' : 'other';
      const avatar = who === 'me' ? '/static/img/avatar-me.svg' : '/static/img/avatar-other.svg';
      const items = Array.isArray(m.items) ? m.items : [];
      const listHtml = items.slice(0,10).map(function(it){
        const idx = (typeof it.index !== 'undefined' && it.index !== null) ? ('#' + it.index) : '';
        const title = it.title || '';
        const hot = it.hot || '';
        const url = it.url || '';
        const line = [
          '<div class="news-row">',
            (idx ? ('<span class="news-index">' + escapeHtml(idx) + '</span>') : ''),
            '<a class="news-title" href="' + escapeHtml(url) + '" target="_blank" rel="noopener noreferrer">' + escapeHtml(title) + '</a>',
            (hot ? ('<span class="news-hot">' + escapeHtml(hot) + '</span>') : ''),
          '</div>'
        ].join('');
        return line;
      }).join('');
      const card = [
        '<div class="news-card">',
          '<div class="news-head">微博热搜</div>',
          (listHtml || '<div class="news-empty">暂无热搜数据</div>'),
        '</div>'
      ].join('');
      const item = who === 'me' ? [
        '<li class="message me">',
          '<div class="bubble">',
            '<div class="nick">' + escapeHtml(m.nickname || '匿名') + '</div>',
            '<div class="text">' + card + '</div>',
            '<div class="time">' + (m.timestamp || '') + '</div>',
          '</div>',
          '<img class="avatar" src="' + avatar + '" alt="头像" />',
        '</li>'
      ].join('') : [
        '<li class="message other">',
          '<img class="avatar" src="' + avatar + '" alt="头像" />',
          '<div class="bubble">',
            '<div class="nick">' + escapeHtml(m.nickname || '匿名') + '</div>',
            '<div class="text">' + card + '</div>',
            '<div class="time">' + (m.timestamp || '') + '</div>',
          '</div>',
        '</li>'
      ].join('');
      $list.append(item);
    } else if(m.type === 'bot_start'){
      const id = m.id || String(Date.now());
      botStreams[id] = '';
      ensureBotItem(id, m.nickname || '成小理', m.timestamp || '');
    } else if(m.type === 'bot_stream'){
      const id = m.id || String(Date.now());
      appendBotDelta(id, m.content || '');
    } else if(m.type === 'bot_end'){
      const id = m.id || String(Date.now());
      if(typeof m.content === 'string' && m.content.length){
        botStreams[id] = m.content;
      }
      finalizeBotStream(id, m.timestamp || '');
    } else {
      const who = (m.nickname || '') === me ? 'me' : 'other';
      const avatar = who === 'me' ? '/static/img/avatar-me.svg' : '/static/img/avatar-other.svg';
      const item = who === 'me' ? [
        '<li class="message me">',
          '<div class="bubble">',
            '<div class="nick">' + escapeHtml(m.nickname || '匿名') + '</div>',
            '<div class="text">' + formatText(m.content) + '</div>',
            '<div class="time">' + (m.timestamp || '') + '</div>',
          '</div>',
          '<img class="avatar" src="' + avatar + '" alt="头像" />',
        '</li>'
      ].join('') : [
        '<li class="message other">',
          '<img class="avatar" src="' + avatar + '" alt="头像" />',
          '<div class="bubble">',
            '<div class="nick">' + escapeHtml(m.nickname || '匿名') + '</div>',
            '<div class="text">' + formatText(m.content) + '</div>',
            '<div class="time">' + (m.timestamp || '') + '</div>',
          '</div>',
        '</li>'
      ].join('');
      $list.append(item);
    }
    // 统一滚动到底部
    scrollMessagesToBottom();
  }

  function formatText(text){
    const safe = escapeHtml(text).replace(/\n/g,'<br/>');
    return safe;
  }

  function escapeHtml(str){
    return String(str).replace(/[&<>\"']/g, function(s){
      switch(s){
        case '&': return '&amp;';
        case '<': return '&lt;';
        case '>': return '&gt;';
        case '"': return '&quot;';
        case "'": return '&#39;';
        default: return s;
      }
    });
  }

  function renderUsers(list){
    const $u = $('#onlineUsers');
    if(!$u.length) return;
    const html = (list || []).map(function(name){
      const isMe = name === me;
      const ava = isMe ? '/static/img/avatar-me.svg' : '/static/img/avatar-other.svg';
      return [
        '<li>',
          '<img class="u-avatar" src="' + ava + '" alt="avatar"/>',
          '<span class="u-name">' + escapeHtml(name) + (isMe ? '（我）' : '') + '</span>',
        '</li>'
      ].join('');
    }).join('');
    $u.html(html);
  }
  function sendText(){
    const $input = $('#input');
    const text = $input.val().trim();
    if(!text) return;
    // 在发送前确保连接已建立
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      alert('连接尚未建立，正在尝试重连，请稍后再试');
      connect();
      return;
    }
    try{
      ws.send(text);
      $input.val('');
    }catch(e){
      alert('连接尚未建立');
      connect();
    }
  }

  function bindToolbar(){
    $('.toolbar .btn[data-at]').on('click', function(){
      const at = $(this).data('at');
      const $input = $('#input');
      const cur = $input.val();
      $input.val((cur ? cur + ' ' : '') + at + ' ');
      $input.focus();
    });
  }

  function bindActions(){
    $('#send').on('click', sendText);
    $('#input').on('keydown', function(e){
      if(e.key === 'Enter'){
        e.preventDefault();
        sendText();
      }
    });
    $('#btnHistory').on('click', function(){
      $.get('/history').then(function(res){
        alert(res.msg || '历史记录正在建设中');
      });
    });
    $('#btnLogout').on('click', function(){
      $.post('/logout').then(function(res){
        if(res && res.ok){
          window.location.href = res.redirect || '/';
        }
      });
    });
  }

  // 统一滚动到底部函数
  function scrollMessagesToBottom() {
    const $list = $('#messages');
    const el = $list.get(0);
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }
  $(function(){
    me = $('.chat-header .me').text().replace(/^我：/, '') || null;
    bindToolbar();
    bindActions();
    connect();
    // 在确保机器人占位后滚动
    scrollMessagesToBottom();
  });
})();