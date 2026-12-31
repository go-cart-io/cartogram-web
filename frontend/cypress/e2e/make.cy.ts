describe('Make cartogram', () => {
  function generateAndOpenPreview() {
    cy.intercept('POST', '/api/v1/cartogram').as('generate')
    cy.get('#generateBtn').click()
    cy.wait('@generate', { responseTimeout: 180000 }).then(({ response }) => {
      expect(response?.statusCode).to.equal(200)
      const { warnings, mapDBKey } = response!.body
      expect(mapDBKey).to.be.a('string').and.not.be.empty
      // Only a warning requires opening the preview manually.
      if (warnings?.length) cy.get('#view-result-btn').click()
      cy.location('pathname', { timeout: 20000 }).should('eq', `/view/key/${mapDBKey}/preview`)
    })
  }

  beforeEach(() => {
    cy.setCookie('tracking', 'do_not_track', { domain: 'localhost' })
    cy.visit('http://localhost:5005/create')
    cy.get('#cookie-consent, iframe[title="Analytics"]').should('not.exist')
  })

  it('can create a cartogram from a predefined map', () => {
    cy.get('#mapSelect').select('world_by_region')
    cy.get('#dtable-cell-8-7').clear()
    cy.get('#dtable-cell-8-7').type('14239980190')
    cy.get('#colorDropdownBtn').click()
    cy.get('#colorDropdownList').contains('a', 'accent').click()
    cy.get('#dtable-vis-7', { timeout: 10000 }).select('contiguous')

    generateAndOpenPreview()
  })

  it('can create multiple cartograms from a geojson file', () => {
    cy.fixture('usa_by_state_since_1959.geojson', null).as('geojsonFile')
    cy.get('#geoFileInput').selectFile('@geojsonFile', { force: true })
    cy.get('#regionColSelect', { timeout: 10000 }).should('be.visible').select('State')

    cy.fixture('usa_by_state_since_1959.csv', null).as('csvFile')
    cy.get('#csvInput').selectFile('@csvFile', { force: true })

    cy.wait(2000) // wait for 2 seconds
    cy.get('#dtable-name-7', { timeout: 10000 }).should('have.value', 'Population')
    cy.get('#dtable-unit-7', { timeout: 10000 }).should('have.value', 'million people')

    cy.get('#dtable-vis-7', { timeout: 10000 }).select('contiguous')
    cy.get('#dtable-vis-8', { timeout: 10000 }).select('contiguous')
    generateAndOpenPreview()
  })
})
