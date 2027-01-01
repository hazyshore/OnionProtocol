// Keep option values, third-party names and local filenames out of the
// legacy text translator. Bind only labels authored by the application.
export function fxOption(value,key){
  const option=new Option("",value);
  window.onionI18n.bind(option,key);
  return option;
}
export function literalOption(value,label=value){
  const option=new Option(label,value);
  option.dataset.onionLiteral="";
  return option;
}

// Keep parameters until the error is displayed so live locale changes can
// re-render an existing message without parsing its translated text.
export function fxError(key,args={}){
  return Object.assign(new Error(globalThis.window?.onionI18n?.t(key,args)??key),{fxKey:key,args});
}
export function showFxError(element,error){
  const key=error.fxKey??(error.name==="InvalidStateError"?"model.fx.decode_error":null);
  if(key)window.onionI18n.bind(element,key,error.args);
  else element.textContent=error.message;
}
