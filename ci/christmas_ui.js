// Trusted chrome only. Rust owns both persistent preferences; no site storage.
(()=>{
    const section=document.querySelector('[data-page="appearance"]');
    if(!section)return;
    const group=document.createElement('section');group.className='section';
    const heading=document.createElement('h2');
    heading.textContent='1.2.6 \ud06c\ub9ac\uc2a4\ub9c8\uc2a4 \ud14c\ub9c8 \uc5c5\ub370\uc774\ud2b8';
    group.append(heading);
    section.insertBefore(group,section.children[1]||null);
    const controls=[];
    for(const [key,id,label,detail] of [
        ['christmas_theme','christmasTheme','\ud06c\ub9ac\uc2a4\ub9c8\uc2a4 \ud14c\ub9c8','\ub044\uba74 \uc774\uc804 \ud14c\ub9c8\ub85c \ub3cc\uc544\uac11\ub2c8\ub2e4.'],
        ['idle_snow','idleSnow','\uc720\ud734 \ub208 \ud6a8\uacfc','5\ucd08 \ub3d9\uc548 \uc785\ub825\uc774 \uc5c6\uc73c\uba74 \ud65c\uc131 \ud0ed\uc5d0 \ub208\uc774 \ub0b4\ub9bd\ub2c8\ub2e4. Windows \ub3d9\uc791 \uc904\uc774\uae30 \uc124\uc815\uc744 \ub530\ub985\ub2c8\ub2e4.']
    ]){
        const row=document.createElement('div');row.className='switch';
        const words=document.createElement('div');
        const title=document.createElement('b');title.textContent=label;
        const description=document.createElement('p');description.textContent=detail;
        words.append(title,description);
        const button=document.createElement('button');button.id=id;button.type='button';
        button.setAttribute('role','switch');button.setAttribute('aria-label',label);
        button.setAttribute('aria-checked','false');button.append(document.createElement('span'));
        button.onclick=()=>send(key,button.getAttribute('aria-checked')==='true'?'off':'on');
        row.append(words,button);group.append(row);controls.push([key,button]);
    }
    const render=window.renderState;
    window.renderState=s=>{
        render(s);
        document.body.classList.toggle('christmas',s.christmas_theme===true);
        for(const [key,button] of controls){button.setAttribute('aria-checked',String(s[key]===true));}
    };
})();
