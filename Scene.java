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

/**
 * What all ten heroes did, for drawing on the map. One file per match:
 * C ms caster ability target  - a registered ability or item use
 * P ms hero ability x y       - where a ground cast was aimed
 * S ms slot state hp maxhp    - a hero's control state or health changed
 * D ms attacker hero value    - damage a hero took, from anyone
 */
public class Scene {
  Entity rules,players;
  int tick;
  double start;
  final String[] selected=new String[10];
  final String[] last=new String[10];
  final PrintWriter out=new PrintWriter(new BufferedWriter(new OutputStreamWriter(System.out)));
  Scene(){ for(int i=0;i<10;i++)selected[i]=String.format("m_vecPlayerTeamData.%04d.m_hSelectedHero",i); }
  static String name(Entity e){return e.getDtClass().getDtName();}
  static int num(Entity e,String k){Object v=e.getProperty(k);return v==null?0:((Number)v).intValue();}
  long ms(){return Math.round(((tick-num(rules,"m_pGameRules.m_nTotalPausedTicks"))/30.0-start)*1000);}

  @OnMessage(CNETMsg_Tick.class) public void clock(CNETMsg_Tick t){tick=t.getTick();}
  @OnEntityCreated public void onCreate(Entity e){
    switch(name(e)){
      case "CDOTA_PlayerResource" -> players=e;
      case "CDOTAGamerulesProxy" -> rules=e;
    }
  }
  @OnMessage(CDOTAUserMsg_SpectatorPlayerUnitOrders.class) public void orders(Context c,CDOTAUserMsg_SpectatorPlayerUnitOrders msg){
    if(start<=0||rules==null)return;
    if(!String.valueOf(dotaunitorder_t.valueOf(msg.getOrderType())).endsWith("CAST_POSITION"))return;
    Entities es=c.getProcessor(Entities.class);
    int id=msg.getAbilityId();
    Entity b=id>0&&id<16384?es.getByIndex(id):null;
    if(b==null)return;
    for(int unit:msg.getUnitsList()){
      Entity h=es.getByIndex(unit);
      if(h==null||!name(h).startsWith("CDOTA_Unit_Hero_"))continue;
      out.println("P "+ms()+" "+name(h).substring(16)+" "+name(b).replace("CDOTA_Ability_","").replace("CDOTA_Item_","")+" "+Math.round(msg.getPosition().getX())+" "+Math.round(msg.getPosition().getY()));
    }
  }
  @OnCombatLogEntry public void event(CombatLogEntry e){
    if(start<=0)return;
    String k=e.getType().toString().replace("DOTA_COMBATLOG_","");
    String a=e.getAttackerName(),t=e.getTargetName();
    if(k.equals("DAMAGE")){
      if(a!=null&&t!=null&&t.startsWith("npc_dota_hero_")&&!e.isTargetIllusion())
        out.println("D "+Math.round((e.getTimestamp()-start)*1000)+" "+a+" "+t+" "+e.getValue());
      return;
    }
    if(!k.equals("ABILITY")&&!k.equals("ITEM"))return;
    if(a==null||!a.startsWith("npc_dota_hero_")||e.isAttackerIllusion())return;
    out.println("C "+Math.round((e.getTimestamp()-start)*1000)+" "+a+" "+e.getInflictorName()+" "+t);
  }
  @OnTickEnd public void sample(Context c,boolean fake){
    if(fake||rules==null||players==null||tick<=0)return;
    start=rules.getFloat("m_pGameRules.m_flGameStartTime");
    if(start<=0||tick%6!=0||Boolean.TRUE.equals(rules.getProperty("m_pGameRules.m_bGamePaused")))return;
    Entities es=c.getProcessor(Entities.class);
    for(int i=0;i<10;i++){
      Entity h=es.getByHandle(num(players,selected[i]));
      if(h==null)continue;
      int hp=num(h,"m_lifeState")==0?num(h,"m_iHealth"):0,max=Math.max(1,num(h,"m_iMaxHealth"));
      long state=h.getLong("m_nUnitState64");
      String key=state+" "+(int)Math.ceil(100.0*hp/max);
      if(key.equals(last[i]))continue;
      last[i]=key;
      out.println("S "+ms()+" "+i+" "+state+" "+hp+" "+max);
    }
  }
  public static void main(String[] args)throws Exception{
    var r=new Scene();
    try(var s=new MappedFileSource(args[0])){new SimpleRunner(s).runWith(r);}
    r.out.flush();
  }
}
