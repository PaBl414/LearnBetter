import { Icon } from "./navigation";
import { coverStyle } from "./coverStyle";

export function SetCover({ id, kind }: {id:string;kind?:string}) {
  const {color,pattern}=coverStyle(id);
  return <span className="set-cover" data-color={color} data-pattern={pattern} data-document={kind==="document"} aria-hidden="true">
    <Icon name={kind==="document"?"exam":"cards"}/>
  </span>;
}
