"""Independent check of the TrustLedger-PQ IEEE 802.15.4 model with ns-3 (lr-wpan + sixlowpan).
Usage: python val.py   (needs the ns3 Python package)"""
import sys, json
from ns import ns
import cppyy
cppyy.cppdef(r'''
#include "ns3/core-module.h"
#include "ns3/network-module.h"
#include "ns3/internet-module.h"
#include "ns3/mobility-module.h"
#include "ns3/lr-wpan-module.h"
#include "ns3/sixlowpan-module.h"
#include "ns3/applications-module.h"
#include "ns3/flow-monitor-module.h"
using namespace ns3;
namespace tlval {
static uint64_t g_phyTx = 0, g_phyTxBytes = 0;
static double g_t0 = 2.0;
static void PhyTx(Ptr<const Packet> p) { if (Simulator::Now().GetSeconds() < g_t0) return; g_phyTx++; g_phyTxBytes += p->GetSize(); }
struct Res { double tx, rx, delay_mean, phy_frames, phy_bytes, sim_time, em_ok; };
Res Run(int nSend, double interval, int payload, double per, double simTime, int seed, bool burst)
{
  g_phyTx = 0; g_phyTxBytes = 0;
  RngSeedManager::SetSeed(1); RngSeedManager::SetRun(seed);
  NodeContainer nodes; nodes.Create(nSend + 1);
  MobilityHelper mob;
  Ptr<ListPositionAllocator> pos = CreateObject<ListPositionAllocator>();
  pos->Add(Vector(0, 0, 0));
  for (int i = 0; i < nSend; i++) { double a = 2 * M_PI * i / nSend; pos->Add(Vector(5 * cos(a), 5 * sin(a), 0)); }
  mob.SetPositionAllocator(pos); mob.SetMobilityModel("ns3::ConstantPositionMobilityModel"); mob.Install(nodes);
  LrWpanHelper lr; NetDeviceContainer ldev = lr.Install(nodes);
  lr.SetExtendedAddresses(ldev); lr.CreateAssociatedPan(ldev, 0);
  double em_ok = 0;
  if (per > 0) {
    for (uint32_t i = 0; i < ldev.GetN(); i++) {
      Ptr<lrwpan::LrWpanNetDevice> d = DynamicCast<lrwpan::LrWpanNetDevice>(ldev.Get(i));
      Ptr<RateErrorModel> em = CreateObject<RateErrorModel>();
      em->SetAttribute("ErrorUnit", StringValue("ERROR_UNIT_PACKET"));
      em->SetAttribute("ErrorRate", DoubleValue(per));
      d->GetPhy()->SetPostReceptionErrorModel(em); em_ok = 1;
    }
  }
  InternetStackHelper inet; inet.SetIpv4StackInstall(false); inet.Install(nodes);
  SixLowPanHelper six; NetDeviceContainer sdev = six.Install(ldev);
  six.AddContext(sdev, 0, Ipv6Prefix("2001:2::", 64), Time(Days(1)));
  Ipv6AddressHelper ip6; ip6.SetBase(Ipv6Address("2001:2::"), Ipv6Prefix(64));
  Ipv6InterfaceContainer ifc = ip6.Assign(sdev);
  for (uint32_t i = 0; i < ifc.GetN(); i++) ifc.SetForwarding(i, false);
  UdpServerHelper srv(9); ApplicationContainer sa = srv.Install(nodes.Get(0)); sa.Start(Seconds(0)); sa.Stop(Seconds(simTime + 5));
  Ptr<UniformRandomVariable> u = CreateObject<UniformRandomVariable>();
  for (int i = 1; i <= nSend; i++) {
    UdpClientHelper cl(ifc.GetAddress(0, 1), 9);
    cl.SetAttribute("MaxPackets", UintegerValue(1000000));
    cl.SetAttribute("Interval", TimeValue(Seconds(interval)));
    cl.SetAttribute("PacketSize", UintegerValue(payload));
    ApplicationContainer ca = cl.Install(nodes.Get(i));
    ca.Start(Seconds(2.0 + u->GetValue(0, interval))); ca.Stop(Seconds(2.0 + simTime));
  }
  Config::ConnectWithoutContextFailSafe("/NodeList/*/DeviceList/*/$ns3::lrwpan::LrWpanNetDevice/Phy/PhyTxBegin", MakeCallback(&PhyTx));
  FlowMonitorHelper fmh; Ptr<FlowMonitor> fm = fmh.InstallAll();
  Simulator::Stop(Seconds(simTime + 8)); Simulator::Run();
  fm->CheckForLostPackets();
  double tx = 0, rx = 0, dsum = 0;
  for (auto &kv : fm->GetFlowStats()) { if (kv.second.txPackets < 5) continue; tx += kv.second.txPackets; rx += kv.second.rxPackets; dsum += kv.second.delaySum.GetSeconds(); }
  Res r{tx, rx, rx > 0 ? dsum / rx : 0, (double)g_phyTx, (double)g_phyTxBytes, simTime, em_ok};
  Simulator::Destroy();
  return r;
}
}
''')
R = cppyy.gbl.tlval
out = []
mode = sys.argv[1] if len(sys.argv) > 1 else 'all'
def run(**k):
    r = R.Run(k['n'], k['iv'], k['S'], k['p'], k['T'], k['seed'], False)
    d = dict(k, tx=r.tx, rx=r.rx, delay=r.delay_mean, phy_frames=r.phy_frames, phy_bytes=r.phy_bytes, em_ok=r.em_ok)
    print(json.dumps(d), flush=True); out.append(d)
if mode in ('single', 'all'):   # one sender, 5 datagrams/s: per-datagram latency, frames and delivery
    for S in (64, 168, 260, 1024):
        for p in (0.0, 0.05, 0.2):
            for seed in (1, 2, 3):
                run(n=1, iv=0.2, S=S, p=p, T=60.0, seed=seed)
if mode in ('load', 'all'):     # 10 senders on one channel, 168-byte datagrams, 5% frame loss
    for rate in (20, 40, 60, 80, 100, 120, 140):     # total datagrams/s offered
        for seed in (1, 2, 3):
            run(n=10, iv=10.0 / rate, S=168, p=0.05, T=60.0, seed=seed)
if mode == 'cap':   # 10 senders, 5% frame loss: delivery vs offered load for short and long datagrams
    for S, rates in ((168, (5, 10, 15, 20, 25, 30)), (1024, (1, 2, 3, 4, 5, 6, 8))):
        for rate in rates:
            for seed in (1, 2, 3, 4, 5):
                run(n=10, iv=10.0 / rate, S=S, p=0.05, T=120.0, seed=seed)
json.dump(out, open('ns3_results_%s.json' % mode, 'w'), indent=1)
