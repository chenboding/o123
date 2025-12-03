(function(){
  // 若未加载jQuery，提示并避免报错
  if (typeof window.$ === 'undefined') {
    document.addEventListener('DOMContentLoaded', function(){
      alert('jQuery未加载，请将 jquery-3.7.1.min.js 拷贝到 /static/js/ 目录后刷新页面');
    });
    return;
  }

  $(function(){
    $('#loginForm').on('submit', function(e){
      e.preventDefault();
      const data = {
        nickname: this.nickname.value.trim(),
        account: this.account.value.trim(),
        password: this.password.value.trim(),
      };
      $.ajax({
        url: '/login', method: 'POST', data,
        success: function(res){
          if(res && res.ok){
            window.location.href = res.redirect || '/chat';
          }else{
            alert(res.msg || '登录失败');
          }
        },
        error: function(){
          alert('网络错误，请稍后重试');
        }
      });
    });
  });
})();