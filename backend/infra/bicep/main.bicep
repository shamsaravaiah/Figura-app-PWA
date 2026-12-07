targetScope = 'resourceGroup'

@description('Environment name')
param environmentName string = 'dev'

@description('Primary location')
param location string = 'swedencentral'

@description('Container image for API')
param apiImage string

@description('Container image for worker')
param workerImage string

var suffix = uniqueString(resourceGroup().id, environmentName)
var namePrefix = 'figura-${environmentName}'

resource logAnalytics 'Microsoft.OperationalInsights/workspaces@2022-10-01' = {
  name: '${namePrefix}-logs'
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: '${namePrefix}-ai'
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logAnalytics.id
  }
}

resource keyVault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: take('figkv${suffix}', 24)
  location: location
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
  }
}

resource storage 'Microsoft.Storage/storageAccounts@2023-01-01' = {
  name: take('figst${suffix}', 24)
  location: location
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    allowBlobPublicAccess: false
    minimumTlsVersion: 'TLS1_2'
  }
}

resource redis 'Microsoft.Cache/redis@2023-08-01' = {
  name: '${namePrefix}-redis'
  location: location
  properties: {
    sku: {
      name: environmentName == 'demo' ? 'Standard' : 'Basic'
      family: 'C'
      capacity: environmentName == 'demo' ? 2 : 0
    }
    enableNonSslPort: false
    minimumTlsVersion: '1.2'
  }
}

resource serviceBus 'Microsoft.ServiceBus/namespaces@2022-10-01-preview' = {
  name: '${namePrefix}-sb'
  location: location
  sku: { name: 'Standard', tier: 'Standard' }
}

var queueNames = ['tagging', 'ingest', 'tryon', 'sizing', 'privacy', 'notify']

resource sbQueues 'Microsoft.ServiceBus/namespaces/queues@2022-10-01-preview' = [for q in queueNames: {
  parent: serviceBus
  name: 'figura-${q}'
  properties: {
    maxDeliveryCount: 10
    lockDuration: 'PT5M'
  }
}]

resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: take('figacr${suffix}', 50)
  location: location
  sku: { name: 'Basic' }
  properties: {
    adminUserEnabled: false
  }
}

resource postgres 'Microsoft.DBforPostgreSQL/flexibleServers@2023-06-01-preview' = {
  name: '${namePrefix}-pg'
  location: location
  sku: {
    name: environmentName == 'demo' ? 'Standard_D8ds_v5' : 'Standard_B2s'
    tier: environmentName == 'demo' ? 'GeneralPurpose' : 'Burstable'
  }
  properties: {
    version: '16'
    administratorLogin: 'figura'
    administratorLoginPassword: 'CHANGE_ME_IN_PARAMS'
    storage: { storageSizeGB: environmentName == 'demo' ? 256 : 32 }
    highAvailability: { mode: 'Disabled' }
  }
}

resource cae 'Microsoft.App/managedEnvironments@2023-05-01' = {
  name: '${namePrefix}-env'
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logAnalytics.properties.customerId
        sharedKey: logAnalytics.listKeys().primarySharedKey
      }
    }
  }
}

resource apiApp 'Microsoft.App/containerApps@2023-05-01' = {
  name: '${namePrefix}-api'
  location: location
  properties: {
    managedEnvironmentId: cae.id
    configuration: {
      ingress: {
        external: true
        targetPort: 8000
      }
    }
    template: {
      containers: [
        {
          name: 'api'
          image: apiImage
          resources: {
            cpu: environmentName == 'demo' ? json('4') : json('1')
            memory: environmentName == 'demo' ? '8Gi' : '2Gi'
          }
          env: [
            { name: 'APP_ENV', value: environmentName }
            { name: 'OTEL_SERVICE_NAME', value: 'figura-api' }
          ]
        }
      ]
      scale: {
        minReplicas: environmentName == 'demo' ? 3 : 1
        maxReplicas: environmentName == 'demo' ? 15 : 3
      }
    }
  }
}

resource workerApp 'Microsoft.App/containerApps@2023-05-01' = {
  name: '${namePrefix}-worker'
  location: location
  properties: {
    managedEnvironmentId: cae.id
    configuration: {}
    template: {
      containers: [
        {
          name: 'worker'
          image: workerImage
          command: ['python', '-m', 'app.worker']
          resources: {
            cpu: environmentName == 'demo' ? json('4') : json('1')
            memory: environmentName == 'demo' ? '8Gi' : '2Gi'
          }
          env: [
            { name: 'APP_ENV', value: environmentName }
            { name: 'OTEL_SERVICE_NAME', value: 'figura-worker' }
          ]
        }
      ]
      scale: {
        minReplicas: environmentName == 'demo' ? 2 : 1
        maxReplicas: environmentName == 'demo' ? 20 : 5
      }
    }
  }
}

output apiFqdn string = apiApp.properties.configuration.ingress.fqdn
output keyVaultName string = keyVault.name
output storageName string = storage.name
output redisName string = redis.name
output postgresName string = postgres.name
output acrLoginServer string = acr.properties.loginServer
