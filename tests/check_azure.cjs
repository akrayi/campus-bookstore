const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const YAML=require('yaml');
const {render}=require('../scripts/render_azure.cjs');
const root=path.resolve(__dirname,'..');
const options={registry:'testregistry.azurecr.io',tag:'a'.repeat(40),revision:'asm-1-30'};
const docs=render(options);
const get=(kind,name)=>docs.find(d=>d.kind===kind&&d.metadata.name===name);
assert.equal(get('Namespace','campus-bookstore').metadata.labels['istio.io/rev'],options.revision);
for(const d of docs.filter(d=>d.kind==='Deployment')){
 const pod=d.spec.template;
 for(const c of [...(pod.spec.initContainers||[]),...pod.spec.containers])
  if(d.metadata.name!=='orders-db') assert.match(c.image,/^testregistry\.azurecr\.io\/.*:a{40}$/);
 if(d.metadata.name==='orders-db') assert.equal(pod.metadata.annotations['sidecar.istio.io/inject'],'false');
}
for(const pvc of docs.filter(d=>d.kind==='PersistentVolumeClaim')) assert.equal(pvc.spec.storageClassName,'bookstore-standard-ssd');
for(const [claim,consumer] of [['orders-db-data','orders-db'],['product-data','product-service']])
 assert.equal(get('PersistentVolumeClaim',claim).metadata.annotations['argocd.argoproj.io/sync-wave'],
              get('Deployment',consumer).metadata.annotations['argocd.argoproj.io/sync-wave'],
              'WaitForFirstConsumer storage must share a wave with its consumer');
assert.equal(get('HorizontalPodAutoscaler','order-service-hpa').metadata.annotations['argocd.argoproj.io/sync-wave'],
             get('Deployment','order-service').metadata.annotations['argocd.argoproj.io/sync-wave']);
assert.equal(get('StorageClass','bookstore-standard-ssd').parameters.skuName,'StandardSSD_LRS');
assert.equal(get('StorageClass','bookstore-standard-ssd').reclaimPolicy,'Retain');
assert.equal(get('Gateway','bookstore-gateway').spec.selector.istio,'aks-istio-ingressgateway-external');
assert.equal(get('VirtualService','bookstore').spec.http[0].route[0].destination.host,'storefront');
assert.equal(get('PeerAuthentication','bookstore-mtls').spec.mtls.mode,'PERMISSIVE');
for(const name of ['product-service','order-service']) assert.equal(get('DestinationRule',name+'-mtls').spec.trafficPolicy.tls.mode,'ISTIO_MUTUAL');
assert.ok(!docs.some(d=>d.kind==='Secret'),'Credentials must stay outside Git');
const sql=get('ConfigMap','orders-db-schema').data['schema.sql'];
assert.equal(sql.trim(),fs.readFileSync(path.join(root,'order-service/schema.sql'),'utf8').trim());
for(const relative of ['deploy/azure/app/application.yaml','deploy/azure/argocd/application.yaml','deploy/azure/monitoring-values.yaml','deploy/azure/istio-pod-monitor.yaml','deploy/azure/loki.yaml','.github/workflows/ci.yml'])
 for(const d of YAML.parseAllDocuments(fs.readFileSync(path.join(root,relative),'utf8'))) assert.deepEqual(d.errors,[],relative);
const argo=YAML.parseAllDocuments(fs.readFileSync(path.join(root,'deploy/azure/argocd/application.yaml'),'utf8')).map(d=>d.toJSON()).find(d=>d.kind==='Application');
assert.equal(argo.spec.source.path,'deploy/azure/app');
assert.equal(argo.spec.syncPolicy.automated.prune,false);
assert.ok(argo.spec.syncPolicy.syncOptions.includes('RespectIgnoreDifferences=true'));
assert.ok(argo.spec.ignoreDifferences.some(d=>d.name==='order-service'&&d.jsonPointers.includes('/spec/replicas')));
const workflow=YAML.parse(fs.readFileSync(path.join(root,'.github/workflows/ci.yml'),'utf8'));
assert.ok(!workflow.jobs['deploy-local'],'Unused laptop deployment removed');
const publish=workflow.jobs['publish-azure'];
assert.deepEqual(publish.needs,['build-and-test','kubernetes-deployment']);
assert.equal(publish.permissions['id-token'],'write');
assert.ok(!JSON.stringify(publish).includes('kubectl apply'),'CI publishes desired state; Argo CD deploys');
assert.throws(()=>render({...options,registry:'bad;command'}));
assert.throws(()=>render({...options,revision:'latest'}));
assert.throws(()=>render({...options,tag:'bad tag'}));
console.log(`Validated ${docs.length} Azure application resources, ACR image replacement, storage, mesh, Argo CD/HPA coordination, and Azure CI.`);
