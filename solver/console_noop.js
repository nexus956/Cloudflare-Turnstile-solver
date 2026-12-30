(function () {
  var names = ['log', 'warn', 'error', 'info', 'debug'];
  for (var i = 0; i < names.length; i++) {
    console[names[i]] = function () {};
  }
})();
