three.js r170 (MIT), copiado de npm three@0.170.0.
Embutido no relatório HTML como data: URL para funcionar offline e via file://.
Para atualizar: npm pack three@<versão> e substitua build/three.module.min.js e examples/jsm/controls/OrbitControls.js.

Visualizador (CS-29): loaders/GLTFLoader.js, utils/SkeletonUtils.js e utils/BufferGeometryUtils.js, do mesmo
three@0.170.0 (examples/jsm/...). Mantêm a estrutura de pastas porque o GLTFLoader importa '../utils/...'.

Visualizador (CS-36): bvh/three-mesh-bvh.module.js = three-mesh-bvh 0.8.3 (MIT, Garrett Johnson), copiado de
npm three-mesh-bvh@0.8.3 (build/index.module.js), a versão da mesma época do three r170 (peer: three >= 0.159).
Usado para o raio da câmera de 3ª pessoa contra o mapa (não atravessar parede). Importado como 'three-mesh-bvh'.
