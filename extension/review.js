// Cloze prompts always use the original wording from the indexed note.
function schedule(previous, remembered, now) {
  const intervals = [1, 3, 7, 14, 30, 60];
  const level = remembered ? Math.min((previous?.level || 0) + 1, intervals.length) : 0;
  return {level, due: now + (level ? intervals[level-1]*86400000 : 600000)};
}

function makeCards(sources) {
  const cards = [];
  const used = new Set();
  for (const source of sources) {
    const text = source.text.split(" — ").at(-1);
    if (used.has(text)) continue;
    used.add(text);
    const terms = text.match(/[\p{L}\p{M}]{4,}/gu) || [];
    const answer = terms.sort((a,b)=>b.length-a.length).find(word =>
      !/^(which|these|those|where|shows|about|there|their|would|should|could|after|before|through|using|because|when|that|this|with|from|have|into)$/i.test(word)
      && text.toLowerCase().split(word.toLowerCase()).length===2);
    if (answer) cards.push({source,answer,prompt:text.replace(answer,"____")});
  }
  // Keep ambiguous blanks available for self-review only.
  const normalize = text => text.normalize("NFKC").toLowerCase().replace(/[\s\p{P}]+/gu," ").trim();
  const answers = new Map();
  for (const card of cards) {
    const key = normalize(card.prompt.replace("____", " BLANK "));
    if (!answers.has(key)) answers.set(key,new Set());
    answers.get(key).add(card.answer.toLowerCase());
  }
  for (const card of cards) {
    const key = normalize(card.prompt.replace("____", " BLANK "));
    if (answers.get(key).size>1) {
      card.options=[];
      continue;
    }
    const options = new Map([[card.answer.toLowerCase(),card.answer]]);
    for (const other of cards) {
      const key = other.answer.toLowerCase();
      if (!options.has(key) && !card.prompt.toLowerCase().includes(key)) options.set(key,other.answer);
      if (options.size===4) break;
    }
    card.options = [...options.values()];
    for(let i=card.options.length-1;i>0;i--) {
      const k=Math.floor(Math.random()*(i+1));
      [card.options[k],card.options[i]]=[card.options[i],card.options[k]];
    }
  }
  return cards;
}
if (typeof module!=="undefined") module.exports={makeCards,schedule};
