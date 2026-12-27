import skadistats.clarity.model.*;
import skadistats.clarity.processor.entities.*;
import skadistats.clarity.processor.runner.*;
import skadistats.clarity.processor.reader.*;
import skadistats.clarity.processor.gameevents.*;
import skadistats.clarity.source.*;
import java.util.*;
import java.io.*;
import skadistats.clarity.wire.shared.common.proto.CommonNetworkBaseTypes.CNETMsg_Tick;

import skadistats.clarity.wire.dota.common.proto.DOTAUserMessages.CDOTAUserMsg_SpectatorPlayerUnitOrders;
import skadistats.clarity.wire.dota.common.proto.DOTACommonMessages.dotaunitorder_t;

public class Replay {
  Entity rules,players,rad,dire;
  int tick, slot, heroID, samples;
  @OnMessage(CDOTAUserMsg_SpectatorPlayerUnitOrders.class) public void orders(Context c,CDOTAUserMsg_SpectatorPlayerUnitOrders msg){
    if(start<=0||players==null||rules==null)return;
    Entities es=c.getProcessor(Entities.class);
    Entity h=es.getByHandle(num(players,selected[slot]));
    if(h==null||!msg.getUnitsList().contains(h.getIndex()))return;
    long ms=Math.round(((tick-num(rules,"m_pGameRules.m_nTotalPausedTicks"))/30.0-start)*1000);
    int id=msg.getAbilityId();
    Entity b=id>0&&id<16384?es.getByIndex(id):null;
    out.println("O "+ms+" "+dotaunitorder_t.valueOf(msg.getOrderType())+" "+(b==null?"-":name(b))+" "+msg.getTargetIndex()+" "+Math.round(msg.getPosition().getX())+" "+Math.round(msg.getPosition().getY())+" "+msg.getQueue());
  }
  double start;
  String unit;
  final String[] selected=new String[24], mask=new String[256], buttons=new String[15];
  final PrintWriter out=new PrintWriter(new BufferedWriter(new OutputStreamWriter(System.out)));
  Replay(int slot,String unit){
    this.slot=slot; this.unit=unit;
    for(int i=0;i<24;i++)selected[i]=String.format("m_vecPlayerTeamData.%04d.m_hSelectedHero",i);
    for(int i=0;i<256;i++)mask[i]=String.format("m_bNPCVisibleState.%04d",i);
    // Seven abilities, the six main slots, then the teleport scroll and the neutral item: they have slots of their own.
    for(int i=0;i<buttons.length;i++)buttons[i]=String.format(i<7?"m_vecAbilities.%04d":"m_hItems.%04d",i<7?i:i<13?i-7:i+2);
  }
  static String name(Entity e){return e.getDtClass().getDtName();}
  static int num(Entity e,String k){Object v=e.getProperty(k);return v==null?0:((Number)v).intValue();}
  static int xy(Entity e,String axis){
    return (num(e,"CBodyComponent.m_cell"+axis)-128)*128 + num(e,"CBodyComponent.m_vec"+axis);
  }
  int vis(Entity team,Entity hero){
    int i=hero.getIndex();
    if(team==null||i>=16384||!team.hasProperty(mask[i/64]))return -1;
    Object x=team.getProperty(mask[i/64]);
    return x==null?-1:(int)((((Number)x).longValue()>>>(i%64))&1);
  }
  @OnMessage(CNETMsg_Tick.class) public void clock(CNETMsg_Tick t){tick=t.getTick();}
  @OnEntityCreated public void onCreate(Entity e){
    switch(name(e)){
      case "CDOTA_PlayerResource" -> players=e;
      case "CDOTAGamerulesProxy" -> rules=e;
      case "CDOTA_DataRadiant" -> rad=e;
      case "CDOTA_DataDire" -> dire=e;
    }
  }
  @OnCombatLogEntry public void event(CombatLogEntry e){
    if(start<=0)return;
    String k=e.getType().toString().replace("DOTA_COMBATLOG_","");
    if(!Set.of("DEATH","ABILITY","ITEM","MODIFIER_ADD","MODIFIER_REMOVE","DAMAGE").contains(k))return;
    String a=e.getAttackerName(),t=e.getTargetName();
    if(!((unit.equals(t)&&!e.isTargetIllusion())||(unit.equals(a)&&!e.isAttackerIllusion()&&("ABILITY".equals(k)||"ITEM".equals(k)||"DEATH".equals(k)))))return;
    String inf=e.getInflictorName();
    out.println("E "+Math.round((e.getTimestamp()-start)*1000)+" "+k+" "+a+" "+t+" "+inf+" "+e.getValue());
  }
  @OnTickEnd public void sample(Context c,boolean fake){
    if(fake||rules==null||players==null||tick<=0)return;
    start=rules.getFloat("m_pGameRules.m_flGameStartTime");
    if(start<=0||Boolean.TRUE.equals(rules.getProperty("m_pGameRules.m_bGamePaused")))return;
    long ms=Math.round(((tick-num(rules,"m_pGameRules.m_nTotalPausedTicks"))/30.0-start)*1000);
    Entities es=c.getProcessor(Entities.class);
    Entity h=es.getByHandle(num(players,selected[slot]));
    if(h==null)return;
    if(samples==0){
      int id=num(players,selected[slot].replace("m_hSelectedHero","m_nSelectedHeroID"));
      if(id!=heroID){
        for(int i=0;i<10;i++)if(num(players,selected[i].replace("m_hSelectedHero","m_nSelectedHeroID"))==heroID){slot=i;break;}
        if(num(players,selected[slot].replace("m_hSelectedHero","m_nSelectedHeroID"))!=heroID)return;
        return;
      }
    }
    samples++;
    StringBuilder row=new StringBuilder("T ").append(ms).append(' ').append(h.getLong("m_nUnitState64")).append(' ').append(num(h,"m_iHealth")).append(' ').append(num(h,"m_flMana")).append(' ').append(num(h,"m_lifeState"));
    for(int i=0;i<10;i++){
      Entity q=es.getByHandle(num(players,selected[i]));
      if(q==null){row.append(" -");continue;}
      row.append(' ').append(name(q).replace("CDOTA_Unit_Hero_","")).append(',').append(xy(q,"X")).append(',').append(xy(q,"Y")).append(',').append(num(q,"m_iTeamNum")).append(',').append(vis(rad,q)).append(',').append(vis(dire,q)).append(',').append(num(q,"m_lifeState"));
    }
    for(int i=0;i<buttons.length;i++){
      if(!h.hasProperty(buttons[i]))continue;
      Entity b=es.getByHandle(num(h,buttons[i]));
      if(b==null||!b.hasProperty("m_fCooldown")||Boolean.TRUE.equals(b.getProperty("m_bHidden")))continue;
      row.append(' ').append(i).append(',').append(name(b).replace("CDOTA_Ability_","").replace("CDOTA_Item_","")).append(',').append(Math.round(1000*b.getFloat("m_fCooldown"))).append(',').append(num(b,"m_iManaCost")).append(',').append(num(b,"m_iLevel")).append(',').append(Boolean.TRUE.equals(b.getProperty("m_bActivated"))?1:0);
    }
    out.println(row);
  }
  public static void main(String[] args)throws Exception{
    var r=new Replay(Integer.parseInt(args[1]),args[2]);
    r.heroID=Integer.parseInt(args[3]);
    try(var s=new MappedFileSource(args[0])){new SimpleRunner(s).runWith(r);}
    if(r.samples==0)throw new IOException("Missing hero data"); r.out.flush();
  }
}
